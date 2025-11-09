# GenIE: Wildfire Smoke Dispersion Analysis Implementation

This repository contains a complete implementation of the **GenIE (Generator-Driven Iterative Data Exploration)** system for wildfire smoke dispersion analysis, as described in the VLDB 2023 vision paper.

## Overview

GenIE seamlessly integrates multiple physics-based simulators (WRF-SFIRE for fire modeling and HYSPLIT for atmospheric transport) with PostgreSQL to enable interactive, simulation-driven data exploration. Instead of manually running simulators, exporting data, and loading into databases, GenIE allows analysts to query simulation results directly through SQL while the system intelligently manages simulator execution.

## Key Features

- **Simulator Integration**: Seamlessly integrates WRF-SFIRE and HYSPLIT simulators
- **Virtual Columns**: Simulation results appear as standard database columns
- **Automatic Orchestration**: Dynamically invokes simulators based on query needs
- **Progressive Refinement**: Start with coarse simulations, refine as needed
- **Result Reuse**: Intelligently caches and reuses previous simulation results
- **Parameter Optimization**: Self-driving parameter selection balancing speed vs. accuracy
- **Multi-Simulator Workflows**: Automatically chains simulators (fire → emissions → dispersion)

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    GenIE Orchestrator                        │
│  ┌────────────────┐  ┌──────────────┐  ┌────────────────┐  │
│  │ Query Executor │  │ State Manager│  │ Parameter      │  │
│  │                │  │              │  │ Optimizer      │  │
│  └────────────────┘  └──────────────┘  └────────────────┘  │
└─────────────────────────────────────────────────────────────┘
           │                    │                    │
           ▼                    ▼                    ▼
    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
    │  WRF-SFIRE   │    │   HYSPLIT    │    │  PostgreSQL  │
    │   Adapter    │    │   Adapter    │    │   Database   │
    └──────────────┘    └──────────────┘    └──────────────┘
           │                    │                    
           ▼                    ▼                    
    ┌──────────────┐    ┌──────────────┐            
    │  Fire Spread │    │  Atmospheric │            
    │  Simulator   │    │  Transport   │            
    └──────────────┘    └──────────────┘            
```

## File Structure

```
genie_wildfire/
├── genie_orchestrator.py      # Core GenIE orchestration engine
├── hysplit_adapter.py          # HYSPLIT simulator adapter
├── wrfsfire_adapter.py         # WRF-SFIRE simulator adapter
├── setup_database.py           # Database schema setup
├── demo_wildfire_analysis.py  # Comprehensive demonstration
├── requirements.txt            # Python dependencies
└── README.md                   # This file
```

## Installation

### Prerequisites

1. **PostgreSQL with PostGIS**
   ```bash
   # Ubuntu/Debian
   sudo apt-get install postgresql postgresql-contrib postgis
   
   # Create database
   sudo -u postgres createdb genie_wildfire
   sudo -u postgres psql genie_wildfire -c "CREATE EXTENSION postgis;"
   ```

2. **Python 3.8+**
   ```bash
   pip install -r requirements.txt
   ```

3. **Simulators** (for production use)
   - **WRF-SFIRE**: Download from https://github.com/openwfm/wrf-fire
   - **HYSPLIT**: Download from https://www.ready.noaa.gov/HYSPLIT.php
   
   Note: The demo can run in simulation mode without actual simulators installed.

### Setup

1. **Clone or download this repository**

2. **Install Python dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure database connection**
   
   Edit database configuration in files:
   ```python
   db_config = {
       'dbname': 'genie_wildfire',
       'user': 'your_username',
       'password': 'your_password',
       'host': 'localhost',
       'port': 5432
   }
   ```

4. **Set up database schema**
   ```bash
   python setup_database.py
   ```

5. **Run demonstrations**
   ```bash
   python demo_wildfire_analysis.py
   ```

## Usage

### Basic Query Example

Query smoke concentrations at monitoring stations:

```python
from genie_orchestrator import GenIEOrchestrator

# Initialize GenIE
db_config = {...}  # your config
genie = GenIEOrchestrator(db_config)

# Register simulators
genie.register_simulator(hysplit_adapter)
genie.register_virtual_column('smoke_dispersion', 'concentration', 'hysplit')

# Execute query - GenIE automatically runs HYSPLIT if needed
query = """
    SELECT 
        s.station_name,
        AVG(d.concentration) as avg_concentration
    FROM monitoring_stations s
    JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
    WHERE d.timestamp >= NOW() - INTERVAL '24 hours'
    GROUP BY s.station_name
    HAVING AVG(d.concentration) > 35;  -- EPA unhealthy threshold
"""

results = genie.execute_query(query)
```

### Query with Parameter Hints

Control simulation parameters for quality vs. speed trade-offs:

```python
query = """
    SELECT station_name, AVG(concentration) as avg_concentration
    FROM monitoring_stations s
    JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
    WHERE d.timestamp >= NOW() - INTERVAL '12 hours'
    GROUP BY station_name;
"""

# Fine-resolution analysis (slower, more accurate)
hints = {
    'spatial_res': 0.01,      # Fine spatial resolution
    'temporal_res': 0.5,      # 30-minute time steps
    'particle_count': 5000,   # More particles
    'quality_threshold': 0.95
}

results = genie.execute_query(query, hints)
```

### Progressive Refinement

Start coarse, refine areas of interest:

```python
# Step 1: Coarse overview
coarse_results = genie.execute_query(overview_query, {
    'spatial_res': 0.1,
    'temporal_res': 3.0
})

# Step 2: Refine high-concentration areas
if max_concentration > threshold:
    fine_results = genie.execute_query(detailed_query, {
        'spatial_res': 0.02,
        'temporal_res': 1.0
    })
```

### Multi-Simulator Integration

Automatically chain fire and smoke models:

```python
# This query requires both WRF-SFIRE and HYSPLIT
query = """
    SELECT 
        fe.fire_name,
        fe.emission_rate,        -- Computed by WRF-SFIRE
        AVG(sd.concentration) as avg_smoke  -- Computed by HYSPLIT
    FROM fire_emissions fe
    JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
    JOIN monitoring_stations ms ON ST_DWithin(sd.grid_cell, ms.location, 0.01)
    WHERE fe.start_time >= NOW() - INTERVAL '48 hours'
    GROUP BY fe.fire_id, fe.fire_name, fe.emission_rate
    ORDER BY avg_smoke DESC;
"""

# GenIE automatically:
# 1. Runs WRF-SFIRE to compute fire emissions
# 2. Uses emissions as input to HYSPLIT
# 3. Runs HYSPLIT for smoke dispersion
# 4. Returns integrated results
results = genie.execute_query(query)
```

## Database Schema

### Core Tables

#### fire_emissions
Fire spread simulation results from WRF-SFIRE:
```sql
CREATE TABLE fire_emissions (
    fire_id SERIAL PRIMARY KEY,
    location GEOMETRY(Point, 4326),
    emission_rate REAL,  -- Virtual column (kg/s)
    start_time TIMESTAMP,
    duration INTEGER,
    fire_intensity REAL,
    burned_area REAL
);
```

#### smoke_dispersion
Atmospheric transport results from HYSPLIT:
```sql
CREATE TABLE smoke_dispersion (
    dispersion_id SERIAL PRIMARY KEY,
    grid_cell GEOMETRY(Point, 4326),
    concentration REAL,  -- Virtual column (μg/m³)
    timestamp TIMESTAMP,
    source_fire_id INTEGER REFERENCES fire_emissions(fire_id)
);
```

#### monitoring_stations
Air quality monitoring locations:
```sql
CREATE TABLE monitoring_stations (
    station_id SERIAL PRIMARY KEY,
    location GEOMETRY(Point, 4326),
    station_name VARCHAR(255),
    station_type VARCHAR(50),
    active BOOLEAN DEFAULT true
);
```

### Virtual Columns

Virtual columns are computed on-demand by simulators:

- `fire_emissions.emission_rate` → Computed by WRF-SFIRE
- `smoke_dispersion.concentration` → Computed by HYSPLIT

GenIE automatically detects when these columns are queried and invokes the appropriate simulators.

## Simulator Adapters

### WRF-SFIRE Adapter

Simulates wildfire spread and emissions:

**Parameters:**
- `spatial_res`: Grid resolution in meters (50-500m)
- `temporal_res`: Time step in minutes (5-60 min)
- `fire_res_ratio`: Fire grid refinement ratio (5-30)
- `run_duration`: Simulation duration in hours

**Outputs:**
- Fire perimeter evolution
- Heat flux
- Emission rates by location and time

### HYSPLIT Adapter

Simulates atmospheric transport and dispersion:

**Parameters:**
- `spatial_res`: Grid resolution in degrees (0.01-0.5°)
- `temporal_res`: Time step in hours (0.25-6 hr)
- `particle_count`: Number of particles (100-10000)
- `vertical_levels`: Number of vertical layers (5-50)
- `run_duration`: Simulation duration in hours

**Outputs:**
- Smoke concentration fields
- Particle trajectories
- Deposition patterns

## Performance Optimization

GenIE implements several optimization strategies:

1. **Result Caching**: Reuses previous simulation results when spatial/temporal coverage overlaps
2. **Incremental Computation**: Only generates data for new areas/times
3. **Parameter Learning**: Learns optimal parameter combinations from query history
4. **Lazy Evaluation**: Delays simulation execution until results are actually needed
5. **Spatial Pruning**: Only simulates regions relevant to the query

## Demonstration Scenarios

The demo script includes 7 comprehensive scenarios:

1. **Basic Query**: Simple smoke concentration lookup
2. **Query with Hints**: User-specified parameter control
3. **Progressive Refinement**: Coarse-to-fine analysis workflow
4. **Multi-Simulator Integration**: Chaining fire and smoke models
5. **Simulation Reuse**: Demonstrating cache effectiveness
6. **Spatial Extent Optimization**: Region-specific simulation
7. **Air Quality Forecasting**: 24-hour prediction workflow

Run all demos:
```bash
python demo_wildfire_analysis.py
```

## API Reference

### GenIEOrchestrator

Main orchestration class:

```python
class GenIEOrchestrator:
    def __init__(self, db_config: Dict[str, str])
    
    def register_simulator(self, adapter: SimulatorAdapter)
    
    def register_virtual_column(self, table: str, column: str, simulator: str)
    
    def execute_query(self, query: str, hints: Optional[Dict] = None) -> List[Dict]
    
    def close()
```

### SimulatorAdapter

Base class for simulator adapters:

```python
class SimulatorAdapter(ABC):
    def configure(self, config: SimulationConfig) -> bool
    
    def execute(self, config: SimulationConfig) -> SimulationState
    
    def estimate_runtime(self, config: SimulationConfig) -> float
    
    def estimate_accuracy(self, config: SimulationConfig) -> float
    
    def parse_results(self, output_path: str) -> List[Dict]
    
    def load_results(self, results: List[Dict], table_name: str) -> bool
```

## Configuration

### Simulator Paths

Update paths in demo script:

```python
wrf_adapter = WRFSFIREAdapter(
    name='wrf-sfire',
    db_connection=genie.db_connection,
    wrf_path='/opt/wrf/main/wrf.exe',           # Update this
    working_dir='/tmp/genie_wrf',
    static_data_dir='/data/wrf_static'          # Update this
)

hysplit_adapter = HYSPLITAdapter(
    name='hysplit',
    db_connection=genie.db_connection,
    hysplit_path='/opt/hysplit/exec/hycs_std',  # Update this
    working_dir='/tmp/genie_hysplit',
    meteo_data_dir='/data/hysplit_meteo'        # Update this
)
```

### Parameter Bounds

Modify parameter ranges in adapters:

```python
def get_parameter_bounds(self) -> Dict[str, Tuple[Any, Any]]:
    return {
        'spatial_res': (0.01, 0.5),     # Adjust as needed
        'temporal_res': (0.25, 6.0),
        'particle_count': (100, 10000),
        'run_duration': (1, 168)
    }
```

## Troubleshooting

### Common Issues

1. **Database Connection Error**
   - Check PostgreSQL is running: `sudo systemctl status postgresql`
   - Verify credentials in `db_config`
   - Ensure PostGIS extension is installed

2. **Simulator Not Found**
   - Verify simulator paths in adapter initialization
   - Check executable permissions
   - For demo mode, simulators generate synthetic data

3. **Memory Issues**
   - Reduce `particle_count` parameter
   - Increase `spatial_res` (coarser grid)
   - Limit simulation `run_duration`

4. **Slow Query Performance**
   - Check if appropriate indexes exist
   - Use parameter hints to control resolution
   - Enable result caching

### Debug Mode

Enable detailed logging:

```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

## Future Enhancements

Planned features:

- [ ] Machine learning-based parameter optimization
- [ ] Real-time simulation monitoring dashboard
- [ ] Support for additional simulators (e.g., CMAQ, CAMx)
- [ ] Distributed execution across compute clusters
- [ ] Query result quality metrics
- [ ] Automatic uncertainty quantification

## Citation

If you use this implementation, please cite the original GenIE paper:

```bibtex
@article{genie2023,
  title={GenIE: Simulator-Driven Iterative Data Exploration for Scientific Discovery},
  author={Colaco, Ashwin Gerard and Boissier, Martin and Mehrotra, Sharad and Rabl, Tilmann},
  journal={Proceedings of the VLDB Endowment},
  volume={17},
  number={1},
  year={2023}
}
```

## License

This implementation is provided for research and educational purposes. Please refer to individual simulator licenses (WRF-SFIRE, HYSPLIT) for their usage terms.

## Contact

For questions or issues, please contact:
- Ashwin Gerard Colaco (acolaco@uci.edu)
- Sharad Mehrotra (sharad@ics.uci.edu)

## Acknowledgments

This implementation is based on the GenIE vision paper published at VLDB 2023. We acknowledge:
- NOAA for HYSPLIT atmospheric transport model
- OpenWFM project for WRF-SFIRE fire modeling system
- PostgreSQL and PostGIS communities
