"""
Database Schema Setup for GenIE Wildfire Smoke Dispersion Case Study

This script creates the necessary database tables and extensions for the
GenIE wildfire smoke dispersion analysis.
"""

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def setup_database(db_config: dict):
    """
    Set up the database schema for GenIE wildfire analysis.
    
    Creates:
    - PostGIS extension
    - Fire emissions tables
    - Smoke dispersion tables
    - Air quality monitoring stations
    - Virtual column metadata
    """
    
    conn = psycopg2.connect(**db_config)
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cur = conn.cursor()
    
    try:
        # Enable PostGIS extension
        logger.info("Enabling PostGIS extension...")
        cur.execute("CREATE EXTENSION IF NOT EXISTS postgis;")
        
        # Create fire emissions table (base table with virtual columns)
        logger.info("Creating fire_emissions table...")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fire_emissions (
                fire_id SERIAL PRIMARY KEY,
                location GEOMETRY(Point, 4326) NOT NULL,
                emission_rate REAL,  -- Virtual column computed by WRF-SFIRE
                start_time TIMESTAMP NOT NULL,
                duration INTEGER,  -- Duration in seconds
                fire_name VARCHAR(255),
                fire_intensity REAL,  -- kW/m
                burned_area REAL,  -- hectares
                fuel_type VARCHAR(50),
                CONSTRAINT valid_duration CHECK (duration > 0)
            );
            
            CREATE INDEX fire_emissions_geom_idx ON fire_emissions USING GIST(location);
            CREATE INDEX fire_emissions_time_idx ON fire_emissions(start_time);
            
            COMMENT ON COLUMN fire_emissions.emission_rate IS 
                'Virtual column: Computed by WRF-SFIRE simulator on demand';
        """)
        
        # Create smoke dispersion table (virtual table populated by HYSPLIT)
        logger.info("Creating smoke_dispersion table...")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS smoke_dispersion (
                dispersion_id SERIAL PRIMARY KEY,
                grid_cell GEOMETRY(Point, 4326) NOT NULL,
                concentration REAL,  -- Virtual column computed by HYSPLIT (μg/m³)
                timestamp TIMESTAMP NOT NULL,
                source_fire_id INTEGER REFERENCES fire_emissions(fire_id),
                vertical_level INTEGER DEFAULT 0,  -- meters above ground
                particle_type VARCHAR(50) DEFAULT 'PM2.5',
                CONSTRAINT valid_concentration CHECK (concentration >= 0)
            );
            
            CREATE INDEX smoke_dispersion_geom_idx ON smoke_dispersion USING GIST(grid_cell);
            CREATE INDEX smoke_dispersion_time_idx ON smoke_dispersion(timestamp);
            CREATE INDEX smoke_dispersion_fire_idx ON smoke_dispersion(source_fire_id);
            
            COMMENT ON COLUMN smoke_dispersion.concentration IS 
                'Virtual column: Computed by HYSPLIT simulator based on fire emissions';
        """)
        
        # Create air quality monitoring stations table
        logger.info("Creating monitoring_stations table...")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS monitoring_stations (
                station_id SERIAL PRIMARY KEY,
                location GEOMETRY(Point, 4326) NOT NULL,
                station_name VARCHAR(255) NOT NULL,
                station_type VARCHAR(50),  -- 'EPA', 'PurpleAir', etc.
                elevation REAL,  -- meters
                established_date DATE,
                active BOOLEAN DEFAULT true,
                metadata JSONB
            );
            
            CREATE INDEX monitoring_stations_geom_idx ON monitoring_stations USING GIST(location);
            CREATE INDEX monitoring_stations_active_idx ON monitoring_stations(active) WHERE active = true;
        """)
        
        # Insert sample monitoring stations (Southern California)
        logger.info("Inserting sample monitoring stations...")
        cur.execute("""
            INSERT INTO monitoring_stations (location, station_name, station_type, elevation, active)
            VALUES 
                (ST_SetSRID(ST_MakePoint(-117.8265, 33.6846), 4326), 'Irvine - UCI', 'EPA', 15, true),
                (ST_SetSRID(ST_MakePoint(-118.2437, 34.0522), 4326), 'Los Angeles - Downtown', 'EPA', 75, true),
                (ST_SetSRID(ST_MakePoint(-117.1611, 32.7157), 4326), 'San Diego - Central', 'EPA', 10, true),
                (ST_SetSRID(ST_MakePoint(-117.3961, 33.9533), 4326), 'Riverside - Main', 'EPA', 250, true),
                (ST_SetSRID(ST_MakePoint(-117.9214, 33.8121), 4326), 'Anaheim - North', 'PurpleAir', 50, true)
            ON CONFLICT DO NOTHING;
        """)
        
        # Create GenIE virtual column registry
        logger.info("Creating virtual column registry...")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS genie_virtual_columns (
                id SERIAL PRIMARY KEY,
                table_name VARCHAR(255) NOT NULL,
                column_name VARCHAR(255) NOT NULL,
                simulator_name VARCHAR(100) NOT NULL,
                computation_dependencies TEXT[],
                default_parameters JSONB,
                description TEXT,
                created_at TIMESTAMP DEFAULT NOW(),
                UNIQUE(table_name, column_name)
            );
        """)
        
        # Register virtual columns
        logger.info("Registering virtual columns...")
        cur.execute("""
            INSERT INTO genie_virtual_columns 
            (table_name, column_name, simulator_name, computation_dependencies, description)
            VALUES 
                ('fire_emissions', 'emission_rate', 'wrf-sfire', 
                 ARRAY['fire_intensity', 'burned_area'], 
                 'Fire emission rate in kg/s computed by WRF-SFIRE'),
                ('smoke_dispersion', 'concentration', 'hysplit', 
                 ARRAY['fire_emissions.emission_rate'], 
                 'Smoke concentration in μg/m³ computed by HYSPLIT atmospheric transport model')
            ON CONFLICT (table_name, column_name) DO NOTHING;
        """)
        
        # Create views for easier querying
        logger.info("Creating analysis views...")
        
        # View for current air quality by station
        cur.execute("""
            CREATE OR REPLACE VIEW current_air_quality AS
            SELECT 
                ms.station_id,
                ms.station_name,
                ms.location,
                AVG(sd.concentration) as avg_concentration,
                MAX(sd.concentration) as peak_concentration,
                COUNT(*) as measurement_count,
                MAX(sd.timestamp) as last_update,
                CASE 
                    WHEN AVG(sd.concentration) <= 12 THEN 'Good'
                    WHEN AVG(sd.concentration) <= 35.4 THEN 'Moderate'
                    WHEN AVG(sd.concentration) <= 55.4 THEN 'Unhealthy for Sensitive Groups'
                    WHEN AVG(sd.concentration) <= 150.4 THEN 'Unhealthy'
                    WHEN AVG(sd.concentration) <= 250.4 THEN 'Very Unhealthy'
                    ELSE 'Hazardous'
                END as air_quality_index
            FROM monitoring_stations ms
            LEFT JOIN smoke_dispersion sd ON ST_DWithin(ms.location, sd.grid_cell, 0.01)  -- Within ~1km
            WHERE ms.active = true
            GROUP BY ms.station_id, ms.station_name, ms.location;
        """)
        
        # View for fire impact zones
        cur.execute("""
            CREATE OR REPLACE VIEW fire_impact_zones AS
            SELECT 
                fe.fire_id,
                fe.fire_name,
                fe.location as fire_location,
                ST_Buffer(fe.location::geography, 50000)::geometry as impact_zone_50km,
                fe.start_time,
                fe.emission_rate,
                fe.fire_intensity,
                COUNT(DISTINCT ms.station_id) as affected_stations,
                AVG(sd.concentration) as avg_smoke_concentration
            FROM fire_emissions fe
            LEFT JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
            LEFT JOIN monitoring_stations ms ON 
                ST_DWithin(fe.location, ms.location, 0.5)  -- Within ~50km
            GROUP BY fe.fire_id, fe.fire_name, fe.location, fe.start_time, 
                     fe.emission_rate, fe.fire_intensity;
        """)
        
        # Create sample fire data for testing
        logger.info("Creating sample fire data...")
        cur.execute("""
            INSERT INTO fire_emissions (location, start_time, duration, fire_name, fuel_type)
            VALUES 
                (ST_SetSRID(ST_MakePoint(-117.8, 33.7), 4326), 
                 NOW() - INTERVAL '2 days', 
                 86400, 
                 'Santiago Fire', 
                 'Chaparral'),
                (ST_SetSRID(ST_MakePoint(-118.0, 34.1), 4326), 
                 NOW() - INTERVAL '1 day', 
                 43200, 
                 'Angeles Fire', 
                 'Mixed Forest')
            ON CONFLICT DO NOTHING;
        """)
        
        logger.info("Database schema setup completed successfully!")
        
        # Print summary
        cur.execute("SELECT COUNT(*) FROM monitoring_stations")
        station_count = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM fire_emissions")
        fire_count = cur.fetchone()[0]
        
        logger.info(f"""
        Setup Summary:
        - Monitoring Stations: {station_count}
        - Fire Emissions: {fire_count}
        - Virtual columns registered: 2
        - Views created: 2
        """)
        
    except Exception as e:
        logger.error(f"Error setting up database: {e}", exc_info=True)
        raise
    finally:
        cur.close()
        conn.close()


def drop_schema(db_config: dict):
    """
    Drop all GenIE tables (for cleanup/reset).
    WARNING: This will delete all data!
    """
    conn = psycopg2.connect(**db_config)
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cur = conn.cursor()
    
    try:
        logger.warning("Dropping all GenIE tables...")
        
        # Drop views first
        cur.execute("DROP VIEW IF EXISTS current_air_quality CASCADE;")
        cur.execute("DROP VIEW IF EXISTS fire_impact_zones CASCADE;")
        
        # Drop tables
        cur.execute("DROP TABLE IF EXISTS genie_virtual_columns CASCADE;")
        cur.execute("DROP TABLE IF EXISTS smoke_dispersion CASCADE;")
        cur.execute("DROP TABLE IF EXISTS fire_emissions CASCADE;")
        cur.execute("DROP TABLE IF EXISTS monitoring_stations CASCADE;")
        
        # Drop GenIE state tables
        cur.execute("DROP TABLE IF EXISTS genie_query_log CASCADE;")
        cur.execute("DROP TABLE IF EXISTS genie_parameter_performance CASCADE;")
        cur.execute("DROP TABLE IF EXISTS genie_simulation_history CASCADE;")
        
        logger.info("All GenIE tables dropped successfully")
        
    except Exception as e:
        logger.error(f"Error dropping tables: {e}")
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    # Example configuration
    db_config = {
        'dbname': 'genie_wildfire',
        'user': 'postgres',
        'password': 'postgres',
        'host': 'localhost',
        'port': 5432
    }
    
    # Setup database
    setup_database(db_config)
