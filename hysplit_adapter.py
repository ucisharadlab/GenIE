"""
HYSPLIT Simulator Adapter for GenIE

This adapter integrates the NOAA HYSPLIT atmospheric transport and dispersion
model into the GenIE framework for smoke dispersion analysis.
"""

import os
import subprocess
import uuid
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Tuple
import numpy as np
import pandas as pd
from pathlib import Path
import logging

from genie_orchestrator import SimulatorAdapter, SimulationConfig, SimulationState

logger = logging.getLogger(__name__)


class HYSPLITAdapter(SimulatorAdapter):
    """
    Adapter for NOAA HYSPLIT atmospheric transport model.
    
    HYSPLIT simulates the dispersion of particles (e.g., smoke, pollutants)
    through the atmosphere based on meteorological data.
    """
    
    def __init__(self, name: str, db_connection, hysplit_path: str, 
                 working_dir: str, meteo_data_dir: str):
        """
        Initialize HYSPLIT adapter.
        
        Args:
            name: Adapter name
            db_connection: Database connection
            hysplit_path: Path to HYSPLIT executable
            working_dir: Directory for simulation runs
            meteo_data_dir: Directory containing meteorological data files
        """
        super().__init__(name, db_connection)
        self.hysplit_path = hysplit_path
        self.working_dir = Path(working_dir)
        self.meteo_data_dir = Path(meteo_data_dir)
        
        # Create working directory if it doesn't exist
        self.working_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"HYSPLIT adapter initialized: {hysplit_path}")
    
    def configure(self, config: SimulationConfig) -> bool:
        """
        Validate HYSPLIT configuration parameters.
        
        Expected parameters:
        - spatial_res: Grid resolution in degrees (e.g., 0.01, 0.05, 0.1)
        - temporal_res: Time step in hours (e.g., 0.25, 1, 3)
        - vertical_levels: Number of vertical levels
        - particle_count: Number of particles to release
        - run_duration: Simulation duration in hours
        """
        required_params = ['spatial_res', 'temporal_res', 'run_duration']
        
        for param in required_params:
            if param not in config.parameters:
                logger.error(f"Missing required parameter: {param}")
                return False
        
        # Validate parameter ranges
        bounds = self.get_parameter_bounds()
        for param, value in config.parameters.items():
            if param in bounds:
                min_val, max_val = bounds[param]
                if not (min_val <= value <= max_val):
                    logger.error(f"Parameter {param}={value} outside bounds [{min_val}, {max_val}]")
                    return False
        
        return True
    
    def execute(self, config: SimulationConfig) -> SimulationState:
        """
        Execute HYSPLIT simulation.
        
        Returns:
            SimulationState with results
        """
        simulation_id = f"hysplit_{uuid.uuid4().hex[:8]}"
        start_time = datetime.now()
        
        # Create simulation-specific directory
        sim_dir = self.working_dir / simulation_id
        sim_dir.mkdir(exist_ok=True)
        
        state = SimulationState(
            simulation_id=simulation_id,
            config=config,
            status='running'
        )
        
        try:
            # Prepare HYSPLIT control file
            control_file = self._create_control_file(config, sim_dir)
            
            # Run HYSPLIT
            logger.info(f"Starting HYSPLIT simulation: {simulation_id}")
            result = self._run_hysplit(control_file, sim_dir)
            
            if result.returncode != 0:
                state.status = 'failed'
                state.metadata['error'] = result.stderr
                logger.error(f"HYSPLIT failed: {result.stderr}")
                return state
            
            # Parse output
            output_file = sim_dir / "cdump"
            results = self.parse_results(str(output_file))
            
            # Load results into database
            table_name = f"smoke_dispersion_{simulation_id}"
            self.load_results(results, table_name)
            
            # Update state
            state.status = 'completed'
            state.execution_time = (datetime.now() - start_time).total_seconds()
            state.output_tables = [table_name]
            state.accuracy_estimate = self.estimate_accuracy(config)
            state.completed_at = datetime.now()
            
            # Calculate spatial/temporal coverage
            state.spatial_coverage = self._calculate_spatial_coverage(results)
            state.temporal_coverage = self._calculate_temporal_coverage(results)
            
            logger.info(f"HYSPLIT simulation completed: {simulation_id} in {state.execution_time:.2f}s")
            
        except Exception as e:
            state.status = 'failed'
            state.metadata['error'] = str(e)
            logger.error(f"HYSPLIT execution error: {e}", exc_info=True)
        
        return state
    
    def _create_control_file(self, config: SimulationConfig, sim_dir: Path) -> Path:
        """
        Create HYSPLIT CONTROL file with simulation parameters.
        
        The CONTROL file specifies:
        - Start time and location
        - Meteorological data files
        - Output grid specifications
        - Particle release parameters
        """
        params = config.parameters
        control_file = sim_dir / "CONTROL"
        
        # Get emission sources from database or config
        sources = self._get_emission_sources(config)
        
        # Default values
        start_time = config.temporal_extent[0] if config.temporal_extent else datetime.now()
        spatial_res = params.get('spatial_res', 0.05)
        temporal_res = params.get('temporal_res', 1.0)
        run_duration = params.get('run_duration', 24)
        vertical_levels = params.get('vertical_levels', 10)
        particle_count = params.get('particle_count', 1000)
        
        # Determine grid extent
        if config.spatial_extent:
            min_lon, min_lat, max_lon, max_lat = config.spatial_extent
        else:
            # Use source locations to determine extent
            lons = [s['lon'] for s in sources]
            lats = [s['lat'] for s in sources]
            min_lon, max_lon = min(lons) - 1, max(lons) + 1
            min_lat, max_lat = min(lats) - 1, max(lats) + 1
        
        # Write CONTROL file
        with open(control_file, 'w') as f:
            # Start time
            f.write(f"{start_time.strftime('%y %m %d %H')}\n")
            
            # Number of starting locations
            f.write(f"{len(sources)}\n")
            
            # Starting locations (lat, lon, height)
            for source in sources:
                f.write(f"{source['lat']:.4f} {source['lon']:.4f} {source['height']:.1f}\n")
            
            # Total run duration (hours)
            f.write(f"{run_duration}\n")
            
            # Vertical motion calculation method (0=input data)
            f.write("0\n")
            
            # Top of model domain (meters AGL)
            f.write(f"{params.get('top_height', 10000)}\n")
            
            # Number of meteorological data files
            meteo_files = self._get_meteo_files(start_time, run_duration)
            f.write(f"{len(meteo_files)}\n")
            
            # Meteorological data files
            for meteo_file in meteo_files:
                f.write(f"{self.meteo_data_dir}/\n")
                f.write(f"{meteo_file}\n")
            
            # Number of pollutant species
            f.write("1\n")
            
            # Pollutant ID and emission rate
            for source in sources:
                emission_rate = source.get('emission_rate', 1.0)
                f.write(f"SMOKE {emission_rate}\n")
            
            # Release particle count per cycle
            f.write(f"{particle_count}\n")
            
            # Output file name
            f.write("./cdump\n")
            
            # Output level (1=ground level)
            f.write("1\n")
            
            # Sampling start time (same as simulation start)
            f.write(f"{start_time.strftime('%y %m %d %H 00')}\n")
            
            # Sampling end time
            end_time = start_time + timedelta(hours=run_duration)
            f.write(f"{end_time.strftime('%y %m %d %H 00')}\n")
            
            # Concentration output specification
            f.write("00 00 00 00 00\n")  # Average for entire period
            
            # Output grid center point
            center_lat = (min_lat + max_lat) / 2
            center_lon = (min_lon + max_lon) / 2
            f.write(f"{center_lat:.4f} {center_lon:.4f}\n")
            
            # Output grid spacing (degrees)
            f.write(f"{spatial_res:.4f} {spatial_res:.4f}\n")
            
            # Output grid span (degrees)
            span_lat = max_lat - min_lat
            span_lon = max_lon - min_lon
            f.write(f"{span_lat:.4f} {span_lon:.4f}\n")
            
            # Output directory
            f.write("./\n")
            
            # Vertical levels for output
            f.write(f"{vertical_levels}\n")
            for i in range(vertical_levels):
                height = i * 100  # Every 100m
                f.write(f"{height}\n")
        
        logger.info(f"Created CONTROL file: {control_file}")
        return control_file
    
    def _get_emission_sources(self, config: SimulationConfig) -> List[Dict[str, Any]]:
        """
        Get emission sources from fire_emissions table or config.
        
        Returns list of sources with lat, lon, height, emission_rate
        """
        # Check if sources are in config
        if 'sources' in config.parameters:
            return config.parameters['sources']
        
        # Query fire_emissions table for sources in spatial/temporal extent
        with self.db_connection.cursor() as cur:
            query = "SELECT * FROM fire_emissions WHERE 1=1"
            params = []
            
            if config.spatial_extent:
                min_lon, min_lat, max_lon, max_lat = config.spatial_extent
                query += """ AND ST_Within(location, 
                    ST_MakeEnvelope(%s, %s, %s, %s, 4326))"""
                params.extend([min_lon, min_lat, max_lon, max_lat])
            
            if config.temporal_extent:
                start_time, end_time = config.temporal_extent
                query += " AND start_time BETWEEN %s AND %s"
                params.extend([start_time, end_time])
            
            cur.execute(query, params)
            rows = cur.fetchall()
            
            sources = []
            for row in rows:
                # Extract coordinates from PostGIS geometry
                cur.execute("SELECT ST_X(location), ST_Y(location) FROM fire_emissions WHERE fire_id = %s", (row[0],))
                lon, lat = cur.fetchone()
                
                sources.append({
                    'fire_id': row[0],
                    'lat': lat,
                    'lon': lon,
                    'height': 100.0,  # Default release height
                    'emission_rate': row[2] if len(row) > 2 else 1.0
                })
            
            if not sources:
                # Default test source if no fires found
                logger.warning("No emission sources found, using default")
                sources = [{
                    'fire_id': 0,
                    'lat': 33.6, 'lon': -117.8,  # Southern California
                    'height': 100.0,
                    'emission_rate': 1.0
                }]
            
            return sources
    
    def _get_meteo_files(self, start_time: datetime, duration_hours: int) -> List[str]:
        """
        Get list of meteorological data files needed for simulation period.
        
        HYSPLIT uses GDAS, NAM, GFS, or other meteorological datasets.
        Files are typically named with date stamps.
        """
        # For GDAS format: gdas1.mon18.w1
        # For this example, assume weekly GDAS files
        files = []
        current_time = start_time
        end_time = start_time + timedelta(hours=duration_hours)
        
        while current_time <= end_time:
            # GDAS week file naming convention
            week_num = current_time.isocalendar()[1]
            filename = f"gdas1.{current_time.strftime('%b').lower()}{current_time.strftime('%y')}.w{week_num}"
            
            if filename not in files:
                files.append(filename)
            
            current_time += timedelta(days=7)
        
        return files
    
    def _run_hysplit(self, control_file: Path, sim_dir: Path) -> subprocess.CompletedProcess:
        """Execute HYSPLIT model"""
        cmd = [
            self.hysplit_path,
            str(control_file)
        ]
        
        result = subprocess.run(
            cmd,
            cwd=sim_dir,
            capture_output=True,
            text=True,
            timeout=3600  # 1 hour timeout
        )
        
        return result
    
    def parse_results(self, output_path: str) -> List[Dict[str, Any]]:
        """
        Parse HYSPLIT output file (cdump).
        
        HYSPLIT outputs concentration data in a binary or text format.
        This parser handles the concentration output.
        """
        results = []
        
        try:
            # HYSPLIT cdump format has concentration grid data
            # Simplified parsing - actual format is more complex
            with open(output_path, 'r') as f:
                lines = f.readlines()
            
            # Skip header lines (varies by output type)
            data_start = 0
            for i, line in enumerate(lines):
                if 'CONCENTRATION' in line.upper():
                    data_start = i + 1
                    break
            
            # Parse concentration data
            for line in lines[data_start:]:
                parts = line.strip().split()
                if len(parts) >= 5:
                    try:
                        result = {
                            'timestamp': datetime.strptime(f"{parts[0]} {parts[1]}", "%y%m%d %H%M"),
                            'lat': float(parts[2]),
                            'lon': float(parts[3]),
                            'concentration': float(parts[4]),
                            'grid_cell': f"POINT({parts[3]} {parts[2]})"
                        }
                        results.append(result)
                    except (ValueError, IndexError):
                        continue
            
            logger.info(f"Parsed {len(results)} concentration records from HYSPLIT output")
            
        except Exception as e:
            logger.error(f"Error parsing HYSPLIT output: {e}")
        
        return results
    
    def load_results(self, results: List[Dict[str, Any]], table_name: str) -> bool:
        """
        Load HYSPLIT results into database table.
        """
        try:
            # Create table if not exists
            with self.db_connection.cursor() as cur:
                cur.execute(f"""
                    CREATE TABLE IF NOT EXISTS {table_name} (
                        id SERIAL PRIMARY KEY,
                        grid_cell GEOMETRY(Point, 4326),
                        concentration REAL,
                        timestamp TIMESTAMP,
                        source_fire_id INTEGER
                    );
                    
                    CREATE INDEX IF NOT EXISTS {table_name}_geom_idx 
                    ON {table_name} USING GIST(grid_cell);
                    
                    CREATE INDEX IF NOT EXISTS {table_name}_time_idx 
                    ON {table_name}(timestamp);
                """)
                
                # Insert results
                for result in results:
                    cur.execute(f"""
                        INSERT INTO {table_name} (grid_cell, concentration, timestamp, source_fire_id)
                        VALUES (ST_GeomFromText(%s, 4326), %s, %s, %s)
                    """, (
                        result['grid_cell'],
                        result['concentration'],
                        result['timestamp'],
                        result.get('source_fire_id', 0)
                    ))
                
                self.db_connection.commit()
                logger.info(f"Loaded {len(results)} records into {table_name}")
                return True
                
        except Exception as e:
            logger.error(f"Error loading HYSPLIT results: {e}")
            self.db_connection.rollback()
            return False
    
    def get_parameter_bounds(self) -> Dict[str, Tuple[Any, Any]]:
        """Return valid parameter ranges for HYSPLIT"""
        return {
            'spatial_res': (0.01, 0.5),  # degrees
            'temporal_res': (0.25, 6.0),  # hours
            'vertical_levels': (5, 50),
            'particle_count': (100, 10000),
            'run_duration': (1, 168),  # hours (up to 1 week)
            'top_height': (5000, 20000)  # meters
        }
    
    def estimate_runtime(self, config: SimulationConfig) -> float:
        """
        Estimate HYSPLIT runtime based on parameters.
        
        Runtime scales with:
        - Spatial resolution (inverse square)
        - Number of particles (linear)
        - Run duration (linear)
        - Number of sources (linear)
        """
        params = config.parameters
        
        # Base runtime (seconds) for reference configuration
        base_runtime = 60.0
        
        # Scaling factors
        spatial_factor = (0.05 / params.get('spatial_res', 0.05)) ** 2
        particle_factor = params.get('particle_count', 1000) / 1000
        duration_factor = params.get('run_duration', 24) / 24
        
        # Get number of sources
        sources = self._get_emission_sources(config)
        source_factor = len(sources) / 1.0
        
        estimated_time = base_runtime * spatial_factor * particle_factor * duration_factor * source_factor
        
        return estimated_time
    
    def estimate_accuracy(self, config: SimulationConfig) -> float:
        """
        Estimate result accuracy based on parameters.
        
        Accuracy improves with:
        - Finer spatial resolution
        - More particles
        - Shorter time steps
        """
        params = config.parameters
        
        # Accuracy components (0-1 scale)
        spatial_accuracy = min(1.0, 0.01 / params.get('spatial_res', 0.05))
        particle_accuracy = min(1.0, params.get('particle_count', 1000) / 5000)
        temporal_accuracy = min(1.0, 0.25 / params.get('temporal_res', 1.0))
        
        # Weighted average
        accuracy = (0.4 * spatial_accuracy + 
                   0.3 * particle_accuracy + 
                   0.3 * temporal_accuracy)
        
        return min(1.0, accuracy)
    
    def _calculate_spatial_coverage(self, results: List[Dict[str, Any]]) -> Dict:
        """Calculate spatial extent of results"""
        if not results:
            return {}
        
        lats = [r['lat'] for r in results]
        lons = [r['lon'] for r in results]
        
        return {
            'min_lat': min(lats),
            'max_lat': max(lats),
            'min_lon': min(lons),
            'max_lon': max(lons)
        }
    
    def _calculate_temporal_coverage(self, results: List[Dict[str, Any]]) -> Dict:
        """Calculate temporal extent of results"""
        if not results:
            return {}
        
        timestamps = [r['timestamp'] for r in results]
        
        return {
            'start_time': min(timestamps).isoformat(),
            'end_time': max(timestamps).isoformat()
        }
