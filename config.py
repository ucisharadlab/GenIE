"""
GenIE Configuration File

Customize these settings for your environment.
"""

import os
from pathlib import Path

# =============================================================================
# Database Configuration
# =============================================================================

DATABASE_CONFIG = {
    'dbname': os.environ.get('GENIE_DB_NAME', 'genie_wildfire'),
    'user': os.environ.get('GENIE_DB_USER', 'postgres'),
    'password': os.environ.get('GENIE_DB_PASSWORD', 'postgres'),
    'host': os.environ.get('GENIE_DB_HOST', 'localhost'),
    'port': int(os.environ.get('GENIE_DB_PORT', 5432))
}

# =============================================================================
# Simulator Paths
# =============================================================================

# WRF-SFIRE Configuration
WRF_CONFIG = {
    'executable': os.environ.get('WRF_EXECUTABLE', '/opt/wrf/main/wrf.exe'),
    'working_dir': os.environ.get('WRF_WORKING_DIR', '/tmp/genie_wrf'),
    'static_data_dir': os.environ.get('WRF_STATIC_DATA', '/data/wrf_static'),
    
    # WRF Preprocessing System (WPS) paths
    'geogrid_exe': os.environ.get('WRF_GEOGRID', '/opt/wrf/WPS/geogrid.exe'),
    'ungrib_exe': os.environ.get('WRF_UNGRIB', '/opt/wrf/WPS/ungrib.exe'),
    'metgrid_exe': os.environ.get('WRF_METGRID', '/opt/wrf/WPS/metgrid.exe'),
    
    # Geographic data
    'geog_data_path': os.environ.get('WRF_GEOG_DATA', '/data/geog'),
}

# HYSPLIT Configuration
HYSPLIT_CONFIG = {
    'executable': os.environ.get('HYSPLIT_EXECUTABLE', '/opt/hysplit/exec/hycs_std'),
    'working_dir': os.environ.get('HYSPLIT_WORKING_DIR', '/tmp/genie_hysplit'),
    'meteo_data_dir': os.environ.get('HYSPLIT_METEO_DATA', '/data/hysplit_meteo'),
    
    # Meteorological data sources
    'gdas_data': os.environ.get('HYSPLIT_GDAS', '/data/hysplit_meteo/gdas'),
    'nam_data': os.environ.get('HYSPLIT_NAM', '/data/hysplit_meteo/nam'),
    'gfs_data': os.environ.get('HYSPLIT_GFS', '/data/hysplit_meteo/gfs'),
}

# =============================================================================
# Default Simulation Parameters
# =============================================================================

# WRF-SFIRE Default Parameters
WRF_DEFAULT_PARAMS = {
    'spatial_res': 100,        # meters
    'temporal_res': 15,        # minutes
    'fire_res_ratio': 10,      # fire grid refinement
    'run_duration': 24,        # hours
    'vertical_levels': 41,
    'top_height': 10000,       # meters
}

# HYSPLIT Default Parameters
HYSPLIT_DEFAULT_PARAMS = {
    'spatial_res': 0.05,       # degrees
    'temporal_res': 1.0,       # hours
    'particle_count': 1000,
    'vertical_levels': 10,
    'run_duration': 24,        # hours
    'top_height': 10000,       # meters
}

# =============================================================================
# Performance Tuning
# =============================================================================

# Maximum runtime for simulations (seconds)
MAX_SIMULATION_RUNTIME = 7200  # 2 hours

# Number of parallel simulations
MAX_PARALLEL_SIMULATIONS = 4

# Cache settings
ENABLE_RESULT_CACHING = True
CACHE_EXPIRATION_HOURS = 168  # 1 week

# Automatic parameter optimization
ENABLE_AUTO_OPTIMIZATION = True
OPTIMIZATION_HISTORY_LIMIT = 100  # Keep last N simulations for learning

# =============================================================================
# Spatial/Temporal Extent Defaults
# =============================================================================

# Default spatial extent (Southern California)
DEFAULT_SPATIAL_EXTENT = {
    'min_lon': -119.0,
    'min_lat': 32.5,
    'max_lon': -117.0,
    'max_lat': 34.5
}

# Default temporal window
DEFAULT_TEMPORAL_WINDOW_HOURS = 24

# =============================================================================
# Quality Thresholds
# =============================================================================

# Minimum accuracy for query results (0-1)
MIN_ACCURACY_THRESHOLD = 0.80

# Accuracy requirements by query type
ACCURACY_REQUIREMENTS = {
    'forecast': 0.85,          # Weather forecasting
    'planning': 0.90,          # Urban planning
    'emergency': 0.95,         # Emergency response
    'research': 0.98           # Scientific research
}

# =============================================================================
# Air Quality Thresholds (EPA Standards)
# =============================================================================

AQI_THRESHOLDS = {
    'PM2.5': {
        'Good': 12.0,                              # μg/m³
        'Moderate': 35.4,
        'Unhealthy_Sensitive': 55.4,
        'Unhealthy': 150.4,
        'Very_Unhealthy': 250.4,
        'Hazardous': float('inf')
    },
    'PM10': {
        'Good': 54,
        'Moderate': 154,
        'Unhealthy_Sensitive': 254,
        'Unhealthy': 354,
        'Very_Unhealthy': 424,
        'Hazardous': float('inf')
    }
}

# =============================================================================
# Logging Configuration
# =============================================================================

LOGGING_CONFIG = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'standard': {
            'format': '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        },
        'detailed': {
            'format': '%(asctime)s - %(name)s - %(levelname)s - %(filename)s:%(lineno)d - %(message)s'
        }
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'level': 'INFO',
            'formatter': 'standard',
            'stream': 'ext://sys.stdout'
        },
        'file': {
            'class': 'logging.handlers.RotatingFileHandler',
            'level': 'DEBUG',
            'formatter': 'detailed',
            'filename': 'genie.log',
            'maxBytes': 10485760,  # 10MB
            'backupCount': 5
        }
    },
    'root': {
        'level': 'INFO',
        'handlers': ['console', 'file']
    }
}

# =============================================================================
# Development/Testing Settings
# =============================================================================

# Use mock simulators (for testing without actual simulator installations)
USE_MOCK_SIMULATORS = os.environ.get('GENIE_USE_MOCK', 'false').lower() == 'true'

# Generate synthetic data for testing
GENERATE_SYNTHETIC_DATA = True

# Number of test fire events to generate
NUM_TEST_FIRES = 5

# Number of test monitoring stations
NUM_TEST_STATIONS = 10

# =============================================================================
# Advanced Settings
# =============================================================================

# Enable progressive refinement
ENABLE_PROGRESSIVE_REFINEMENT = True

# Initial coarse resolution multiplier
COARSE_RESOLUTION_FACTOR = 5.0

# Refinement trigger threshold (if results exceed this, refine)
REFINEMENT_TRIGGER_THRESHOLD = 0.7

# Maximum refinement iterations
MAX_REFINEMENT_ITERATIONS = 3

# Enable multi-simulator optimization
ENABLE_MULTI_SIMULATOR_OPTIMIZATION = True

# Cross-simulator dependency tracking
TRACK_SIMULATOR_DEPENDENCIES = True

# =============================================================================
# Resource Limits
# =============================================================================

# Memory limit per simulation (MB)
MEMORY_LIMIT_MB = 4096

# CPU cores per simulation
CPU_CORES_PER_SIMULATION = 4

# Disk space limit for simulation outputs (GB)
DISK_SPACE_LIMIT_GB = 100

# =============================================================================
# Helper Functions
# =============================================================================

def get_database_url():
    """Get SQLAlchemy database URL"""
    return (f"postgresql://{DATABASE_CONFIG['user']}:{DATABASE_CONFIG['password']}"
            f"@{DATABASE_CONFIG['host']}:{DATABASE_CONFIG['port']}"
            f"/{DATABASE_CONFIG['dbname']}")


def ensure_directories():
    """Create necessary working directories"""
    directories = [
        WRF_CONFIG['working_dir'],
        HYSPLIT_CONFIG['working_dir'],
    ]
    
    for directory in directories:
        Path(directory).mkdir(parents=True, exist_ok=True)


def validate_config():
    """Validate configuration settings"""
    errors = []
    
    # Check database connection
    try:
        import psycopg2
        conn = psycopg2.connect(**DATABASE_CONFIG)
        conn.close()
    except Exception as e:
        errors.append(f"Database connection failed: {e}")
    
    # Check simulator executables (if not using mocks)
    if not USE_MOCK_SIMULATORS:
        if not Path(WRF_CONFIG['executable']).exists():
            errors.append(f"WRF executable not found: {WRF_CONFIG['executable']}")
        
        if not Path(HYSPLIT_CONFIG['executable']).exists():
            errors.append(f"HYSPLIT executable not found: {HYSPLIT_CONFIG['executable']}")
    
    if errors:
        print("Configuration validation errors:")
        for error in errors:
            print(f"  - {error}")
        return False
    
    print("Configuration validation passed")
    return True


if __name__ == "__main__":
    # Run validation
    ensure_directories()
    validate_config()
    
    # Print configuration summary
    print("\nGenIE Configuration Summary:")
    print(f"Database: {DATABASE_CONFIG['dbname']} @ {DATABASE_CONFIG['host']}")
    print(f"WRF Working Dir: {WRF_CONFIG['working_dir']}")
    print(f"HYSPLIT Working Dir: {HYSPLIT_CONFIG['working_dir']}")
    print(f"Use Mock Simulators: {USE_MOCK_SIMULATORS}")
    print(f"Result Caching: {ENABLE_RESULT_CACHING}")
    print(f"Auto Optimization: {ENABLE_AUTO_OPTIMIZATION}")
