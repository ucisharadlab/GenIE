"""
GenIE Wildfire Smoke Dispersion Analysis Demo

This script demonstrates the complete GenIE workflow for wildfire smoke
dispersion analysis, integrating WRF-SFIRE and HYSPLIT simulators.
"""

import psycopg2
from datetime import datetime, timedelta
import logging
import json
from pathlib import Path

from genie_orchestrator import GenIEOrchestrator, SimulationConfig, ExecutionMode
from hysplit_adapter import HYSPLITAdapter
from wrfsfire_adapter import WRFSFIREAdapter

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def print_section(title: str):
    """Print a formatted section header"""
    logger.info("\n" + "=" * 80)
    logger.info(f"  {title}")
    logger.info("=" * 80 + "\n")


def demo_basic_query(genie: GenIEOrchestrator):
    """
    Demonstrate a basic query that triggers simulator execution.
    
    This query finds smoke concentrations at monitoring stations.
    GenIE will automatically:
    1. Detect the virtual 'concentration' column
    2. Run HYSPLIT to compute concentrations
    3. Execute the query
    """
    print_section("DEMO 1: Basic Smoke Concentration Query")
    
    query = """
        SELECT 
            s.station_name,
            s.location,
            AVG(d.concentration) as avg_concentration,
            MAX(d.concentration) as peak_concentration,
            COUNT(*) as data_points
        FROM monitoring_stations s
        JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
        WHERE d.timestamp >= NOW() - INTERVAL '24 hours'
        GROUP BY s.station_id, s.station_name, s.location
        HAVING AVG(d.concentration) > 12.0  -- Above 'Good' AQI threshold
        ORDER BY avg_concentration DESC;
    """
    
    logger.info("Executing query:")
    logger.info(query)
    
    # Execute with default parameters
    results = genie.execute_query(query)
    
    logger.info(f"\nQuery returned {len(results)} stations with elevated smoke levels:")
    for row in results:
        logger.info(f"  - {row['station_name']}: "
                   f"Avg={row['avg_concentration']:.2f} μg/m³, "
                   f"Peak={row['peak_concentration']:.2f} μg/m³")


def demo_query_with_hints(genie: GenIEOrchestrator):
    """
    Demonstrate a query with simulation parameter hints.
    
    The user provides hints to control simulation quality vs. speed.
    """
    print_section("DEMO 2: Query with Parameter Hints")
    
    query = """
        SELECT 
            s.station_id,
            s.station_name,
            AVG(d.concentration) as avg_concentration,
            MAX(d.concentration) as peak_concentration
        FROM monitoring_stations s
        JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.005)
        WHERE d.timestamp BETWEEN '2024-08-15 00:00' AND '2024-08-17 23:59'
        GROUP BY s.station_id, s.station_name
        HAVING AVG(d.concentration) > 35;  -- EPA unhealthy threshold
    """
    
    # Provide hints for high-resolution analysis
    hints = {
        'spatial_res': 0.01,  # Fine spatial resolution (HYSPLIT)
        'temporal_res': 0.5,  # 30-minute time steps (HYSPLIT)
        'particle_count': 5000,  # More particles for better accuracy
        'quality_threshold': 0.95  # Require high accuracy
    }
    
    logger.info("Executing query with hints:")
    logger.info(f"Query: {query}")
    logger.info(f"Hints: {json.dumps(hints, indent=2)}")
    
    results = genie.execute_query(query, hints)
    
    logger.info(f"\nHigh-resolution analysis found {len(results)} affected stations:")
    for row in results:
        logger.info(f"  - {row['station_name']}: "
                   f"Avg={row['avg_concentration']:.2f} μg/m³")


def demo_progressive_refinement(genie: GenIEOrchestrator):
    """
    Demonstrate progressive refinement workflow.
    
    Start with coarse resolution for quick overview, then refine
    for areas of interest.
    """
    print_section("DEMO 3: Progressive Refinement")
    
    # Step 1: Coarse overview
    logger.info("Step 1: Running coarse simulation for overview...")
    
    coarse_query = """
        SELECT 
            COUNT(DISTINCT s.station_id) as affected_stations,
            AVG(d.concentration) as avg_concentration,
            MAX(d.concentration) as max_concentration
        FROM monitoring_stations s
        JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.05)
        WHERE d.timestamp >= NOW() - INTERVAL '12 hours';
    """
    
    coarse_hints = {
        'spatial_res': 0.1,  # Coarse resolution
        'temporal_res': 3.0,  # 3-hour steps
        'particle_count': 500
    }
    
    coarse_results = genie.execute_query(coarse_query, coarse_hints)
    
    if coarse_results:
        result = coarse_results[0]
        logger.info(f"Coarse results: {result['affected_stations']} stations affected, "
                   f"Max concentration: {result['max_concentration']:.2f} μg/m³")
        
        # Step 2: Refine for high-concentration areas
        if result['max_concentration'] > 50:
            logger.info("\nStep 2: Detected high concentrations, refining analysis...")
            
            fine_query = """
                SELECT 
                    s.station_name,
                    s.location,
                    d.concentration,
                    d.timestamp
                FROM monitoring_stations s
                JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
                WHERE d.concentration > 50
                ORDER BY d.concentration DESC
                LIMIT 10;
            """
            
            fine_hints = {
                'spatial_res': 0.02,  # Fine resolution
                'temporal_res': 1.0,  # 1-hour steps
                'particle_count': 3000
            }
            
            fine_results = genie.execute_query(fine_query, fine_hints)
            
            logger.info(f"High-resolution analysis of critical areas:")
            for row in fine_results:
                logger.info(f"  - {row['station_name']}: "
                           f"{row['concentration']:.2f} μg/m³ at {row['timestamp']}")


def demo_multi_simulator_integration(genie: GenIEOrchestrator):
    """
    Demonstrate integration of multiple simulators.
    
    This query requires both WRF-SFIRE (fire emissions) and
    HYSPLIT (atmospheric transport).
    """
    print_section("DEMO 4: Multi-Simulator Integration")
    
    query = """
        SELECT 
            fe.fire_name,
            fe.location as fire_location,
            fe.emission_rate,
            fe.fire_intensity,
            COUNT(DISTINCT ms.station_id) as affected_stations,
            AVG(sd.concentration) as avg_smoke_impact,
            MAX(sd.concentration) as max_smoke_impact
        FROM fire_emissions fe
        JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
        JOIN monitoring_stations ms ON ST_DWithin(sd.grid_cell, ms.location, 0.01)
        WHERE fe.start_time >= NOW() - INTERVAL '48 hours'
          AND sd.timestamp >= NOW() - INTERVAL '24 hours'
        GROUP BY fe.fire_id, fe.fire_name, fe.location, fe.emission_rate, fe.fire_intensity
        ORDER BY max_smoke_impact DESC;
    """
    
    logger.info("Executing multi-simulator query:")
    logger.info(query)
    logger.info("\nGenIE will automatically:")
    logger.info("  1. Run WRF-SFIRE to compute fire emissions")
    logger.info("  2. Use emissions as input to HYSPLIT")
    logger.info("  3. Run HYSPLIT for smoke dispersion")
    logger.info("  4. Join results and return integrated analysis")
    
    hints = {
        'spatial_res': 0.05,
        'temporal_res': 1.5
    }
    
    results = genie.execute_query(query, hints)
    
    logger.info(f"\nIntegrated fire-smoke analysis:")
    for row in results:
        logger.info(f"  - {row['fire_name']}:")
        logger.info(f"      Emission rate: {row['emission_rate']:.2f} kg/s")
        logger.info(f"      Affected stations: {row['affected_stations']}")
        logger.info(f"      Max smoke impact: {row['max_smoke_impact']:.2f} μg/m³")


def demo_simulation_reuse(genie: GenIEOrchestrator):
    """
    Demonstrate simulation result reuse.
    
    GenIE intelligently reuses previous simulation results when
    they cover the requested spatial/temporal extent.
    """
    print_section("DEMO 5: Simulation Result Reuse")
    
    query = """
        SELECT 
            s.station_name,
            AVG(d.concentration) as avg_concentration
        FROM monitoring_stations s
        JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
        WHERE s.station_name LIKE '%Irvine%'
          AND d.timestamp >= NOW() - INTERVAL '12 hours'
        GROUP BY s.station_name;
    """
    
    logger.info("First execution (will run simulators):")
    start_time = datetime.now()
    results1 = genie.execute_query(query)
    time1 = (datetime.now() - start_time).total_seconds()
    logger.info(f"First execution took {time1:.2f} seconds")
    
    logger.info("\nSecond execution (should reuse cached results):")
    start_time = datetime.now()
    results2 = genie.execute_query(query)
    time2 = (datetime.now() - start_time).total_seconds()
    logger.info(f"Second execution took {time2:.2f} seconds")
    
    speedup = time1 / time2 if time2 > 0 else float('inf')
    logger.info(f"\nSpeedup from reuse: {speedup:.1f}x")


def demo_spatial_extent_queries(genie: GenIEOrchestrator):
    """
    Demonstrate queries with spatial extent filtering.
    
    GenIE only generates simulation data for the required spatial region.
    """
    print_section("DEMO 6: Spatial Extent Optimization")
    
    # Query 1: Small region (Irvine area)
    logger.info("Query 1: Small spatial extent (Irvine area)")
    small_query = """
        SELECT 
            COUNT(*) as data_points,
            AVG(concentration) as avg_concentration
        FROM smoke_dispersion
        WHERE ST_Within(grid_cell, 
                       ST_MakeEnvelope(-117.9, 33.6, -117.7, 33.8, 4326))
          AND timestamp >= NOW() - INTERVAL '6 hours';
    """
    
    small_hints = {'spatial_res': 0.01, 'temporal_res': 1.0}
    start = datetime.now()
    results = genie.execute_query(small_query, small_hints)
    time_small = (datetime.now() - start).total_seconds()
    
    logger.info(f"Small extent query: {time_small:.2f}s")
    if results:
        logger.info(f"Data points: {results[0]['data_points']}, "
                   f"Avg: {results[0]['avg_concentration']:.2f} μg/m³")
    
    # Query 2: Large region (All of Southern California)
    logger.info("\nQuery 2: Large spatial extent (Southern California)")
    large_query = """
        SELECT 
            COUNT(*) as data_points,
            AVG(concentration) as avg_concentration
        FROM smoke_dispersion
        WHERE ST_Within(grid_cell, 
                       ST_MakeEnvelope(-119.0, 32.5, -117.0, 34.5, 4326))
          AND timestamp >= NOW() - INTERVAL '6 hours';
    """
    
    start = datetime.now()
    results = genie.execute_query(large_query, small_hints)
    time_large = (datetime.now() - start).total_seconds()
    
    logger.info(f"Large extent query: {time_large:.2f}s")
    if results:
        logger.info(f"Data points: {results[0]['data_points']}, "
                   f"Avg: {results[0]['avg_concentration']:.2f} μg/m³")


def demo_air_quality_forecast(genie: GenIEOrchestrator):
    """
    Demonstrate air quality forecasting workflow.
    
    Predict air quality for next 24 hours based on current fire conditions.
    """
    print_section("DEMO 7: Air Quality Forecasting")
    
    query = """
        SELECT 
            s.station_name,
            s.location,
            d.timestamp,
            d.concentration,
            CASE 
                WHEN d.concentration <= 12 THEN 'Good'
                WHEN d.concentration <= 35.4 THEN 'Moderate'
                WHEN d.concentration <= 55.4 THEN 'Unhealthy for Sensitive Groups'
                WHEN d.concentration <= 150.4 THEN 'Unhealthy'
                WHEN d.concentration <= 250.4 THEN 'Very Unhealthy'
                ELSE 'Hazardous'
            END as aqi_category
        FROM monitoring_stations s
        CROSS JOIN smoke_dispersion d
        WHERE ST_DWithin(s.location, d.grid_cell, 0.01)
          AND d.timestamp BETWEEN NOW() AND NOW() + INTERVAL '24 hours'
          AND s.active = true
        ORDER BY s.station_name, d.timestamp;
    """
    
    forecast_hints = {
        'spatial_res': 0.05,
        'temporal_res': 3.0,  # 3-hour forecast intervals
        'run_duration': 24,  # 24-hour forecast
        'particle_count': 2000
    }
    
    logger.info("Generating 24-hour air quality forecast...")
    logger.info("Simulator parameters: " + json.dumps(forecast_hints, indent=2))
    
    results = genie.execute_query(query, forecast_hints)
    
    # Group results by station
    from collections import defaultdict
    by_station = defaultdict(list)
    for row in results:
        by_station[row['station_name']].append(row)
    
    logger.info(f"\nForecast for {len(by_station)} monitoring stations:")
    for station_name, forecasts in list(by_station.items())[:3]:  # Show first 3
        logger.info(f"\n  {station_name}:")
        for forecast in forecasts[:4]:  # Show first 4 time points
            logger.info(f"    {forecast['timestamp']}: "
                       f"{forecast['concentration']:.1f} μg/m³ "
                       f"({forecast['aqi_category']})")


def main():
    """
    Main demonstration function.
    
    Sets up GenIE and runs all demonstration scenarios.
    """
    print_section("GenIE Wildfire Smoke Dispersion Analysis")
    logger.info("Initializing GenIE system...")
    
    # Database configuration
    db_config = {
        'dbname': 'genie_wildfire',
        'user': 'postgres',
        'password': 'postgres',
        'host': 'localhost',
        'port': 5432
    }
    
    # Create GenIE orchestrator
    genie = GenIEOrchestrator(db_config)
    
    # Register simulator adapters
    logger.info("Registering simulator adapters...")
    
    # WRF-SFIRE for fire modeling
    wrf_adapter = WRFSFIREAdapter(
        name='wrf-sfire',
        db_connection=genie.db_connection,
        wrf_path='/opt/wrf/main/wrf.exe',
        working_dir='/tmp/genie_wrf',
        static_data_dir='/data/wrf_static'
    )
    genie.register_simulator(wrf_adapter)
    
    # HYSPLIT for atmospheric transport
    hysplit_adapter = HYSPLITAdapter(
        name='hysplit',
        db_connection=genie.db_connection,
        hysplit_path='/opt/hysplit/exec/hycs_std',
        working_dir='/tmp/genie_hysplit',
        meteo_data_dir='/data/hysplit_meteo'
    )
    genie.register_simulator(hysplit_adapter)
    
    # Register virtual columns
    logger.info("Registering virtual columns...")
    genie.register_virtual_column('fire_emissions', 'emission_rate', 'wrf-sfire')
    genie.register_virtual_column('smoke_dispersion', 'concentration', 'hysplit')
    
    logger.info("GenIE initialization complete!\n")
    
    # Run demonstrations
    try:
        demo_basic_query(genie)
        demo_query_with_hints(genie)
        demo_progressive_refinement(genie)
        demo_multi_simulator_integration(genie)
        demo_simulation_reuse(genie)
        demo_spatial_extent_queries(genie)
        demo_air_quality_forecast(genie)
        
        print_section("All Demonstrations Completed Successfully!")
        
    except Exception as e:
        logger.error(f"Error during demonstration: {e}", exc_info=True)
    finally:
        genie.close()
        logger.info("GenIE system closed")


if __name__ == "__main__":
    main()
