"""
WRF-SFIRE Simulator Adapter for GenIE

This adapter integrates the WRF-SFIRE wildfire spread model into the GenIE
framework for fire behavior prediction and emissions modeling.
"""

import os
import subprocess
import uuid
import json
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Tuple
import numpy as np
from pathlib import Path
import logging

from genie_orchestrator import SimulatorAdapter, SimulationConfig, SimulationState

logger = logging.getLogger(__name__)


class WRFSFIREAdapter(SimulatorAdapter):
    """
    Adapter for WRF-SFIRE coupled atmosphere-fire model.
    
    WRF-SFIRE simulates:
    - Fire spread based on weather, terrain, and fuel conditions
    - Fire-atmosphere interactions
    - Emissions from combustion
    """
    
    def __init__(self, name: str, db_connection, wrf_path: str,
                 working_dir: str, static_data_dir: str):
        """
        Initialize WRF-SFIRE adapter.
        
        Args:
            name: Adapter name
            db_connection: Database connection
            wrf_path: Path to WRF-SFIRE executable (wrf.exe)
            working_dir: Directory for simulation runs
            static_data_dir: Directory with static geographic data (terrain, fuel)
        """
        super().__init__(name, db_connection)
        self.wrf_path = wrf_path
        self.working_dir = Path(working_dir)
        self.static_data_dir = Path(static_data_dir)
        
        # Create working directory
        self.working_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"WRF-SFIRE adapter initialized: {wrf_path}")
    
    def configure(self, config: SimulationConfig) -> bool:
        """
        Validate WRF-SFIRE configuration.
        
        Expected parameters:
        - spatial_res: Grid resolution in meters (e.g., 50, 100, 250)
        - temporal_res: Time step in minutes (e.g., 5, 15, 30)
        - fire_res_ratio: Fire grid refinement ratio (e.g., 10, 20)
        - run_duration: Simulation duration in hours
        - ignition_points: Fire ignition locations
        """
        required_params = ['spatial_res', 'temporal_res', 'run_duration']
        
        for param in required_params:
            if param not in config.parameters:
                logger.error(f"Missing required parameter: {param}")
                return False
        
        # Validate ranges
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
        Execute WRF-SFIRE simulation.
        
        Returns:
            SimulationState with fire spread results
        """
        simulation_id = f"wrfsfire_{uuid.uuid4().hex[:8]}"
        start_time = datetime.now()
        
        # Create simulation directory
        sim_dir = self.working_dir / simulation_id
        sim_dir.mkdir(exist_ok=True)
        
        state = SimulationState(
            simulation_id=simulation_id,
            config=config,
            status='running'
        )
        
        try:
            # Prepare WRF namelist
            namelist_file = self._create_namelist(config, sim_dir)
            
            # Prepare initial conditions
            self._prepare_initial_conditions(config, sim_dir)
            
            # Run WRF-SFIRE
            logger.info(f"Starting WRF-SFIRE simulation: {simulation_id}")
            result = self._run_wrf(sim_dir)
            
            if result.returncode != 0:
                state.status = 'failed'
                state.metadata['error'] = result.stderr
                logger.error(f"WRF-SFIRE failed: {result.stderr}")
                return state
            
            # Parse output
            output_file = sim_dir / "wrfout_d01"
            results = self.parse_results(str(output_file))
            
            # Load results into database
            emissions_table = f"fire_emissions_{simulation_id}"
            self.load_results(results, emissions_table)
            
            # Update state
            state.status = 'completed'
            state.execution_time = (datetime.now() - start_time).total_seconds()
            state.output_tables = [emissions_table]
            state.accuracy_estimate = self.estimate_accuracy(config)
            state.completed_at = datetime.now()
            
            # Coverage information
            state.spatial_coverage = self._calculate_spatial_coverage(results)
            state.temporal_coverage = self._calculate_temporal_coverage(results)
            
            logger.info(f"WRF-SFIRE completed: {simulation_id} in {state.execution_time:.2f}s")
            
        except Exception as e:
            state.status = 'failed'
            state.metadata['error'] = str(e)
            logger.error(f"WRF-SFIRE execution error: {e}", exc_info=True)
        
        return state
    
    def _create_namelist(self, config: SimulationConfig, sim_dir: Path) -> Path:
        """
        Create WRF namelist.input file.
        
        The namelist controls all WRF-SFIRE settings including:
        - Domain configuration
        - Physics options
        - Fire model parameters
        - Output specifications
        """
        params = config.parameters
        namelist_file = sim_dir / "namelist.input"
        
        # Determine domain extent
        if config.spatial_extent:
            min_lon, min_lat, max_lon, max_lat = config.spatial_extent
        else:
            # Default to Southern California
            min_lon, min_lat = -118.5, 33.0
            max_lon, max_lat = -117.0, 34.5
        
        # Calculate grid dimensions
        spatial_res = params.get('spatial_res', 100)  # meters
        dx = spatial_res
        dy = spatial_res
        
        # Approximate grid points (simplified)
        e_we = int((max_lon - min_lon) * 111000 / dx)  # ~111km per degree
        e_sn = int((max_lat - min_lat) * 111000 / dy)
        
        # Time parameters
        start_datetime = config.temporal_extent[0] if config.temporal_extent else datetime.now()
        run_duration = params.get('run_duration', 24)  # hours
        end_datetime = start_datetime + timedelta(hours=run_duration)
        
        dt = params.get('temporal_res', 15) * 60  # convert minutes to seconds
        
        # Fire parameters
        fire_res_ratio = params.get('fire_res_ratio', 10)
        
        # Write namelist
        with open(namelist_file, 'w') as f:
            f.write("&time_control\n")
            f.write(f" run_days = 0,\n")
            f.write(f" run_hours = {run_duration},\n")
            f.write(f" run_minutes = 0,\n")
            f.write(f" run_seconds = 0,\n")
            f.write(f" start_year = {start_datetime.year},\n")
            f.write(f" start_month = {start_datetime.month},\n")
            f.write(f" start_day = {start_datetime.day},\n")
            f.write(f" start_hour = {start_datetime.hour},\n")
            f.write(f" end_year = {end_datetime.year},\n")
            f.write(f" end_month = {end_datetime.month},\n")
            f.write(f" end_day = {end_datetime.day},\n")
            f.write(f" end_hour = {end_datetime.hour},\n")
            f.write(" interval_seconds = 10800,\n")
            f.write(" input_from_file = .true.,\n")
            f.write(" history_interval = 60,\n")  # Output every hour
            f.write(" frames_per_outfile = 1,\n")
            f.write(" restart = .false.,\n")
            f.write(" restart_interval = 1440,\n")
            f.write("/\n\n")
            
            f.write("&domains\n")
            f.write(" time_step = {:.0f},\n".format(dt))
            f.write(" max_dom = 1,\n")
            f.write(f" e_we = {e_we},\n")
            f.write(f" e_sn = {e_sn},\n")
            f.write(" e_vert = 41,\n")
            f.write(f" dx = {dx},\n")
            f.write(f" dy = {dy},\n")
            f.write(" grid_id = 1,\n")
            f.write(" parent_id = 0,\n")
            f.write(" i_parent_start = 1,\n")
            f.write(" j_parent_start = 1,\n")
            f.write(" parent_grid_ratio = 1,\n")
            f.write(" parent_time_step_ratio = 1,\n")
            f.write(" num_metgrid_levels = 27,\n")
            f.write(f" sr_x = {fire_res_ratio},\n")
            f.write(f" sr_y = {fire_res_ratio},\n")
            f.write("/\n\n")
            
            f.write("&physics\n")
            f.write(" mp_physics = 3,\n")
            f.write(" ra_lw_physics = 1,\n")
            f.write(" ra_sw_physics = 1,\n")
            f.write(" radt = 30,\n")
            f.write(" sf_sfclay_physics = 1,\n")
            f.write(" sf_surface_physics = 2,\n")
            f.write(" bl_pbl_physics = 1,\n")
            f.write(" bldt = 0,\n")
            f.write(" cu_physics = 0,\n")
            f.write(" cudt = 5,\n")
            f.write(" isfflx = 1,\n")
            f.write(" ifsnow = 0,\n")
            f.write(" icloud = 1,\n")
            f.write(" surface_input_source = 1,\n")
            f.write(" num_soil_layers = 4,\n")
            f.write("/\n\n")
            
            f.write("&fire\n")
            f.write(" ifire = 2,\n")  # Enable fire model
            f.write(" fire_fuel_read = 0,\n")
            f.write(" fire_fuel_cat = 1,\n")
            f.write(" fire_print_msg = 1,\n")
            f.write(" fire_print_file = 1,\n")
            
            # Get ignition points
            ignition_points = self._get_ignition_points(config)
            if ignition_points:
                f.write(" fire_num_ignitions = {},\n".format(len(ignition_points)))
                for i, point in enumerate(ignition_points, 1):
                    # Convert lat/lon to grid coordinates (simplified)
                    i_coord = int((point['lon'] - min_lon) * 111000 / dx)
                    j_coord = int((point['lat'] - min_lat) * 111000 / dy)
                    
                    f.write(f" fire_ignition_start_x{i} = {i_coord},\n")
                    f.write(f" fire_ignition_start_y{i} = {j_coord},\n")
                    f.write(f" fire_ignition_end_x{i} = {i_coord + 5},\n")
                    f.write(f" fire_ignition_end_y{i} = {j_coord + 5},\n")
                    f.write(f" fire_ignition_ros{i} = 1,\n")
                    f.write(f" fire_ignition_start_time{i} = 0,\n")
                    f.write(f" fire_ignition_end_time{i} = 600,\n")
            
            f.write("/\n\n")
            
            f.write("&dynamics\n")
            f.write(" w_damping = 0,\n")
            f.write(" diff_opt = 1,\n")
            f.write(" km_opt = 4,\n")
            f.write(" diff_6th_opt = 0,\n")
            f.write(" diff_6th_factor = 0.12,\n")
            f.write(" base_temp = 290.,\n")
            f.write(" damp_opt = 0,\n")
            f.write(" zdamp = 5000.,\n")
            f.write(" dampcoef = 0.2,\n")
            f.write(" khdif = 0,\n")
            f.write(" kvdif = 0,\n")
            f.write(" non_hydrostatic = .true.,\n")
            f.write(" moist_adv_opt = 1,\n")
            f.write(" scalar_adv_opt = 1,\n")
            f.write("/\n\n")
            
            f.write("&bdy_control\n")
            f.write(" spec_bdy_width = 5,\n")
            f.write(" spec_zone = 1,\n")
            f.write(" relax_zone = 4,\n")
            f.write(" specified = .true.,\n")
            f.write(" nested = .false.,\n")
            f.write("/\n\n")
            
            f.write("&namelist_quilt\n")
            f.write(" nio_tasks_per_group = 0,\n")
            f.write(" nio_groups = 1,\n")
            f.write("/\n")
        
        logger.info(f"Created WRF namelist: {namelist_file}")
        return namelist_file
    
    def _get_ignition_points(self, config: SimulationConfig) -> List[Dict[str, Any]]:
        """
        Get fire ignition points from configuration or database.
        """
        if 'ignition_points' in config.parameters:
            return config.parameters['ignition_points']
        
        # Query database for fire events in the spatial/temporal extent
        ignition_points = []
        
        # For demonstration, return default ignition point
        if config.spatial_extent:
            min_lon, min_lat, max_lon, max_lat = config.spatial_extent
            center_lon = (min_lon + max_lon) / 2
            center_lat = (min_lat + max_lat) / 2
            
            ignition_points = [{
                'lat': center_lat,
                'lon': center_lon,
                'time': 0
            }]
        
        return ignition_points
    
    def _prepare_initial_conditions(self, config: SimulationConfig, sim_dir: Path):
        """
        Prepare initial and boundary conditions for WRF.
        This would typically involve running WPS (WRF Preprocessing System).
        """
        # In a real implementation, would:
        # 1. Run geogrid to create static geographic data
        # 2. Run ungrib to extract meteorological data
        # 3. Run metgrid to interpolate met data to domain
        # 4. Create wrfinput and wrfbdy files
        
        logger.info("Preparing initial conditions (simplified)")
        pass
    
    def _run_wrf(self, sim_dir: Path) -> subprocess.CompletedProcess:
        """Execute WRF-SFIRE"""
        cmd = [
            'mpirun', '-np', '4',  # Use 4 MPI processes
            self.wrf_path
        ]
        
        result = subprocess.run(
            cmd,
            cwd=sim_dir,
            capture_output=True,
            text=True,
            timeout=7200  # 2 hour timeout
        )
        
        return result
    
    def parse_results(self, output_path: str) -> List[Dict[str, Any]]:
        """
        Parse WRF-SFIRE output (wrfout file).
        
        WRF output is in NetCDF format containing:
        - Fire perimeter
        - Heat flux
        - Smoke emissions
        - Atmospheric variables
        """
        results = []
        
        try:
            # Would use netCDF4 library to read wrfout file
            # For this demonstration, create synthetic results
            
            logger.info("Parsing WRF-SFIRE output (simplified)")
            
            # Simulate fire emissions data
            # In reality, would extract from NetCDF:
            # - FGRNHFX (ground heat flux)
            # - FIRE_AREA (burned area)
            # - Tracer emissions
            
            base_time = datetime.now()
            
            for hour in range(24):
                for lat_offset in np.linspace(-0.1, 0.1, 10):
                    for lon_offset in np.linspace(-0.1, 0.1, 10):
                        lat = 33.6 + lat_offset
                        lon = -117.8 + lon_offset
                        
                        # Simulate emission rate (kg/s)
                        emission_rate = np.random.uniform(0.1, 2.0)
                        
                        results.append({
                            'location': f"POINT({lon} {lat})",
                            'lat': lat,
                            'lon': lon,
                            'emission_rate': emission_rate,
                            'timestamp': base_time + timedelta(hours=hour),
                            'fire_intensity': emission_rate * 100,  # kW/m
                            'burned_area': 0.01  # hectares
                        })
            
            logger.info(f"Generated {len(results)} fire emission records")
            
        except Exception as e:
            logger.error(f"Error parsing WRF-SFIRE output: {e}")
        
        return results
    
    def load_results(self, results: List[Dict[str, Any]], table_name: str) -> bool:
        """
        Load WRF-SFIRE results into fire_emissions table.
        """
        try:
            with self.db_connection.cursor() as cur:
                # Create table
                cur.execute(f"""
                    CREATE TABLE IF NOT EXISTS {table_name} (
                        fire_id SERIAL PRIMARY KEY,
                        location GEOMETRY(Point, 4326),
                        emission_rate REAL,
                        start_time TIMESTAMP,
                        duration INTEGER,
                        fire_intensity REAL,
                        burned_area REAL
                    );
                    
                    CREATE INDEX IF NOT EXISTS {table_name}_geom_idx 
                    ON {table_name} USING GIST(location);
                    
                    CREATE INDEX IF NOT EXISTS {table_name}_time_idx 
                    ON {table_name}(start_time);
                """)
                
                # Insert results
                for result in results:
                    cur.execute(f"""
                        INSERT INTO {table_name} 
                        (location, emission_rate, start_time, duration, fire_intensity, burned_area)
                        VALUES (ST_GeomFromText(%s, 4326), %s, %s, %s, %s, %s)
                    """, (
                        result['location'],
                        result['emission_rate'],
                        result['timestamp'],
                        3600,  # 1 hour duration
                        result.get('fire_intensity', 0),
                        result.get('burned_area', 0)
                    ))
                
                self.db_connection.commit()
                logger.info(f"Loaded {len(results)} records into {table_name}")
                return True
                
        except Exception as e:
            logger.error(f"Error loading WRF-SFIRE results: {e}")
            self.db_connection.rollback()
            return False
    
    def get_parameter_bounds(self) -> Dict[str, Tuple[Any, Any]]:
        """Return valid parameter ranges for WRF-SFIRE"""
        return {
            'spatial_res': (50, 500),  # meters
            'temporal_res': (5, 60),  # minutes
            'fire_res_ratio': (5, 30),  # fire grid refinement
            'run_duration': (1, 168)  # hours
        }
    
    def estimate_runtime(self, config: SimulationConfig) -> float:
        """
        Estimate WRF-SFIRE runtime.
        
        WRF runtime scales with:
        - Domain size (grid points)
        - Time steps
        - Fire grid refinement
        """
        params = config.parameters
        
        # Base runtime for reference config (seconds)
        base_runtime = 300.0
        
        # Spatial resolution impact (inverse square)
        spatial_factor = (100 / params.get('spatial_res', 100)) ** 2
        
        # Temporal resolution impact (inverse)
        temporal_factor = (15 / params.get('temporal_res', 15))
        
        # Fire resolution impact
        fire_factor = (params.get('fire_res_ratio', 10) / 10) ** 1.5
        
        # Duration impact
        duration_factor = params.get('run_duration', 24) / 24
        
        estimated_time = (base_runtime * spatial_factor * temporal_factor * 
                         fire_factor * duration_factor)
        
        return estimated_time
    
    def estimate_accuracy(self, config: SimulationConfig) -> float:
        """
        Estimate accuracy based on resolution parameters.
        """
        params = config.parameters
        
        # Higher resolution = higher accuracy
        spatial_accuracy = min(1.0, 50 / params.get('spatial_res', 100))
        temporal_accuracy = min(1.0, 5 / params.get('temporal_res', 15))
        fire_accuracy = min(1.0, params.get('fire_res_ratio', 10) / 20)
        
        # Weighted combination
        accuracy = (0.5 * spatial_accuracy + 
                   0.3 * temporal_accuracy + 
                   0.2 * fire_accuracy)
        
        return min(1.0, accuracy)
    
    def _calculate_spatial_coverage(self, results: List[Dict[str, Any]]) -> Dict:
        """Calculate spatial extent of fire results"""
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
