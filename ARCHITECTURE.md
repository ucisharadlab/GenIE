# GenIE System Architecture

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                           User / Application                         │
│                                                                       │
│  SQL Queries with Virtual Columns:                                   │
│  SELECT station_name, AVG(concentration)                             │
│  FROM monitoring_stations s                                          │
│  JOIN smoke_dispersion d ON ST_DWithin(...)                         │
│  WHERE timestamp >= NOW() - INTERVAL '24 hours'                      │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│                       GenIE Orchestrator                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────────┐  │
│  │Query Parser  │  │State Manager │  │Parameter Optimizer       │  │
│  │              │  │              │  │                          │  │
│  │• Detect      │  │• Track sims  │  │• Learn from history      │  │
│  │  virtual     │  │• Cache       │  │• Balance speed/accuracy  │  │
│  │  columns     │  │  results     │  │• Select parameters       │  │
│  │• Extract     │  │• Reuse data  │  │                          │  │
│  │  extents     │  │              │  │                          │  │
│  └──────────────┘  └──────────────┘  └──────────────────────────┘  │
│                                                                       │
│  ┌────────────────────────────────────────────────────────────────┐ │
│  │              Virtual Column Registry                            │ │
│  │  • fire_emissions.emission_rate → wrf-sfire                   │ │
│  │  • smoke_dispersion.concentration → hysplit                    │ │
│  └────────────────────────────────────────────────────────────────┘ │
└───────────────────┬───────────────────────┬─────────────────────────┘
                    │                       │
        ┌───────────┴──────────┐   ┌────────┴──────────┐
        │                      │   │                    │
        ▼                      ▼   ▼                    ▼
┌──────────────────┐  ┌──────────────────┐  ┌──────────────────────┐
│  WRF-SFIRE       │  │    HYSPLIT       │  │  PostgreSQL/PostGIS  │
│  Adapter         │  │    Adapter       │  │                      │
│                  │  │                  │  │  • fire_emissions    │
│• Configure       │  │• Configure       │  │  • smoke_dispersion  │
│• Execute         │  │• Execute         │  │  • monitoring_       │
│• Parse results   │  │• Parse results   │  │    stations          │
│• Load to DB      │  │• Load to DB      │  │  • State tables      │
│• Estimate cost   │  │• Estimate cost   │  │                      │
└────────┬─────────┘  └────────┬─────────┘  └──────────────────────┘
         │                     │
         ▼                     ▼
┌──────────────────┐  ┌──────────────────┐
│  WRF-SFIRE       │  │    HYSPLIT       │
│  Simulator       │  │    Simulator     │
│                  │  │                  │
│  Fire Spread     │  │  Atmospheric     │
│  Emissions       │  │  Transport       │
│  Heat Flux       │  │  Dispersion      │
│                  │  │  Concentrations  │
└──────────────────┘  └──────────────────┘
```

## Data Flow: Query Execution

```
1. User submits SQL query
         │
         ▼
2. Query Parser analyzes query
   • Identifies virtual columns: "concentration"
   • Extracts spatial extent: ST_DWithin(...)
   • Extracts temporal extent: timestamp >= ...
         │
         ▼
3. Virtual Column Registry consulted
   • concentration → HYSPLIT simulator
   • Requires: fire_emissions.emission_rate
         │
         ▼
4. Dependency Resolution
   • emission_rate → WRF-SFIRE simulator
   • Must run WRF-SFIRE first, then HYSPLIT
         │
         ▼
5. State Manager checks cache
   • Query history database
   • Spatial/temporal coverage check
   • Can reuse? → Skip to step 8
         │
         ▼
6. Parameter Optimizer
   • User hints: spatial_res=0.01
   • Historical performance data
   • Quality requirements
   • → Optimized parameter set
         │
         ▼
7. Simulator Execution (Chain)
   │
   ├─→ WRF-SFIRE Adapter
   │     │
   │     ├─→ Create namelist.input
   │     ├─→ Execute wrf.exe
   │     ├─→ Parse wrfout NetCDF
   │     ├─→ Extract emission_rate
   │     └─→ Load to fire_emissions table
   │
   └─→ HYSPLIT Adapter (uses WRF-SFIRE output)
         │
         ├─→ Query fire_emissions for sources
         ├─→ Create CONTROL file
         ├─→ Execute hycs_std
         ├─→ Parse cdump output
         ├─→ Extract concentration fields
         └─→ Load to smoke_dispersion table
         │
         ▼
8. Execute original SQL query
   • Now all virtual columns populated
   • Standard PostgreSQL execution
   • Join with monitoring_stations
         │
         ▼
9. State Manager records execution
   • Update simulation history
   • Record parameters used
   • Store spatial/temporal coverage
   • Log performance metrics
         │
         ▼
10. Return results to user
```

## Multi-Simulator Workflow Example

```
Query: Fire impact on air quality
══════════════════════════════════

SELECT fe.fire_name, AVG(sd.concentration)
FROM fire_emissions fe
JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
JOIN monitoring_stations ms ON ST_DWithin(...)
WHERE fe.start_time >= NOW() - INTERVAL '48 hours'
GROUP BY fe.fire_name


Execution Flow:
═══════════════

Step 1: Fire Spread Simulation (WRF-SFIRE)
┌────────────────────────────────────────┐
│ Input:                                 │
│ • Ignition points                      │
│ • Meteorological data                  │
│ • Terrain data                         │
│ • Fuel types                           │
│                                        │
│ WRF-SFIRE Execution                    │
│ • Spatial resolution: 100m             │
│ • Temporal resolution: 15 min          │
│ • Fire grid refinement: 10x            │
│                                        │
│ Output:                                │
│ • Fire perimeter evolution             │
│ • Emission rates by location/time      │
│ • Heat flux                            │
└────────────────────────────────────────┘
                │
                ▼
        [fire_emissions table]
                │
                ▼

Step 2: Atmospheric Transport (HYSPLIT)
┌────────────────────────────────────────┐
│ Input:                                 │
│ • Emission sources (from WRF-SFIRE)    │
│ • Meteorological fields                │
│ • Terrain data                         │
│                                        │
│ HYSPLIT Execution                      │
│ • Spatial resolution: 0.05°            │
│ • Temporal resolution: 1 hour          │
│ • Particle count: 1000                 │
│                                        │
│ Output:                                │
│ • Concentration fields                 │
│ • Particle trajectories                │
│ • Deposition patterns                  │
└────────────────────────────────────────┘
                │
                ▼
        [smoke_dispersion table]
                │
                ▼

Step 3: Query Execution
┌────────────────────────────────────────┐
│ Join fire_emissions + smoke_dispersion │
│ Join with monitoring_stations          │
│ Spatial predicate: ST_DWithin          │
│ Temporal filter: last 48 hours         │
│ Aggregate: AVG(concentration)          │
└────────────────────────────────────────┘
                │
                ▼
            [Results]
```

## State Management Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    State Manager                             │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  ┌────────────────────────────────────────────────────┐    │
│  │  genie_simulation_history                          │    │
│  │  ┌───────────────────────────────────────────┐    │    │
│  │  │ simulation_id                              │    │    │
│  │  │ simulator_name: "hysplit"                 │    │    │
│  │  │ config: {spatial_res: 0.05, ...}          │    │    │
│  │  │ status: "completed"                        │    │    │
│  │  │ execution_time: 180.5s                     │    │    │
│  │  │ accuracy_estimate: 0.92                    │    │    │
│  │  │ spatial_coverage: {min_lat, max_lat, ...} │    │    │
│  │  │ temporal_coverage: {start_time, end_time} │    │    │
│  │  │ output_tables: ["smoke_dispersion_xyz"]   │    │    │
│  │  └───────────────────────────────────────────┘    │    │
│  └────────────────────────────────────────────────────┘    │
│                                                              │
│  ┌────────────────────────────────────────────────────┐    │
│  │  genie_parameter_performance                       │    │
│  │  ┌───────────────────────────────────────────┐    │    │
│  │  │ simulator_name: "hysplit"                 │    │    │
│  │  │ parameters: {spatial_res: 0.05, ...}      │    │    │
│  │  │ execution_time: 180.5s                     │    │    │
│  │  │ accuracy: 0.92                             │    │    │
│  │  │ query_pattern: "smoke_at_stations"        │    │    │
│  │  └───────────────────────────────────────────┘    │    │
│  └────────────────────────────────────────────────────┘    │
│                                                              │
│  ┌────────────────────────────────────────────────────┐    │
│  │  genie_query_log                                   │    │
│  │  ┌───────────────────────────────────────────┐    │    │
│  │  │ query_text: "SELECT station_name, ..."    │    │    │
│  │  │ virtual_columns: ["concentration"]        │    │    │
│  │  │ simulators_invoked: ["hysplit"]           │    │    │
│  │  │ execution_time: 185.2s                     │    │    │
│  │  │ result_quality: 0.92                       │    │    │
│  │  └───────────────────────────────────────────┘    │    │
│  └────────────────────────────────────────────────────┘    │
│                                                              │
│  Functions:                                                  │
│  • record_simulation()                                       │
│  • find_reusable_simulation()                               │
│  • log_query()                                               │
│  • get_performance_history()                                │
└─────────────────────────────────────────────────────────────┘
```

## Progressive Refinement Workflow

```
┌──────────────────────────────────────────────────────────┐
│ Phase 1: Coarse Overview                                 │
├──────────────────────────────────────────────────────────┤
│                                                           │
│ Query: Get regions with smoke concentration > 50 μg/m³   │
│                                                           │
│ Parameters (Coarse):                                      │
│ • spatial_res: 0.1° (~10km)                              │
│ • temporal_res: 3 hours                                   │
│ • particle_count: 500                                     │
│                                                           │
│ Runtime: ~60 seconds                                      │
│ Accuracy: ~70%                                            │
│                                                           │
│ Results: 3 regions identified with high concentration    │
└──────────────────────────────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ Decision Point: Refinement Needed?                       │
├──────────────────────────────────────────────────────────┤
│                                                           │
│ IF max_concentration > 50:                                │
│   → Trigger fine-resolution simulation                    │
│                                                           │
│ ELSE:                                                     │
│   → Return coarse results                                 │
│                                                           │
└──────────────────────────────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ Phase 2: Fine-Resolution Refinement                      │
├──────────────────────────────────────────────────────────┤
│                                                           │
│ Query: Detailed analysis of high-concentration regions   │
│                                                           │
│ Parameters (Fine):                                        │
│ • spatial_res: 0.02° (~2km)                              │
│ • temporal_res: 1 hour                                    │
│ • particle_count: 3000                                    │
│ • spatial_extent: Limited to 3 identified regions        │
│                                                           │
│ Runtime: ~120 seconds (but only 3 small regions)         │
│ Accuracy: ~95%                                            │
│                                                           │
│ Results: High-accuracy concentration fields               │
└──────────────────────────────────────────────────────────┘
                         │
                         ▼
                   Final Results
        (Fast overview + Accurate details)
```

## Component Interaction Diagram

```
┌─────────────┐
│   Query     │
│   Parser    │◄────────── SQL Query with Virtual Columns
└──────┬──────┘
       │
       │ Detected: smoke_dispersion.concentration
       │
       ▼
┌──────────────────┐
│ Virtual Column   │
│    Registry      │
└──────┬───────────┘
       │
       │ Lookup: concentration → HYSPLIT
       │
       ▼
┌──────────────────┐
│  State Manager   │
│                  │
│  1. Check cache  │
│  2. Find match?  │
└──────┬───────────┘
       │
       ├─── Yes ──→ Reuse results ──→ Execute SQL ──→ Results
       │
       └─── No ───┐
                  │
                  ▼
           ┌──────────────────┐
           │    Parameter     │
           │    Optimizer     │
           │                  │
           │ • User hints     │
           │ • History        │
           │ • Constraints    │
           └──────┬───────────┘
                  │
                  │ Optimized config
                  │
                  ▼
           ┌──────────────────┐
           │  Simulator       │
           │  Adapter         │
           │                  │
           │ 1. Configure     │
           │ 2. Execute       │
           │ 3. Parse         │
           │ 4. Load to DB    │
           └──────┬───────────┘
                  │
                  │ Results loaded
                  │
                  ▼
           ┌──────────────────┐
           │   PostgreSQL     │
           │                  │
           │ Execute original │
           │ SQL query        │
           └──────┬───────────┘
                  │
                  ▼
              Results
```

## Class Hierarchy

```
SimulatorAdapter (ABC)
├── configure(config) : bool
├── execute(config) : SimulationState
├── estimate_runtime(config) : float
├── estimate_accuracy(config) : float
├── parse_results(path) : List[Dict]
└── load_results(results, table) : bool
        │
        ├─── HYSPLITAdapter
        │    ├── _create_control_file()
        │    ├── _get_emission_sources()
        │    ├── _get_meteo_files()
        │    ├── _run_hysplit()
        │    └── _calculate_coverage()
        │
        └─── WRFSFIREAdapter
             ├── _create_namelist()
             ├── _get_ignition_points()
             ├── _prepare_initial_conditions()
             ├── _run_wrf()
             └── _calculate_coverage()


GenIEOrchestrator
├── register_simulator(adapter)
├── register_virtual_column(table, col, sim)
├── execute_query(query, hints)
├── _identify_virtual_columns(query)
├── _determine_simulators(vcols)
├── _create_simulation_configs(sims)
├── _extract_query_extent(query)
├── _optimize_parameters(sim, extent)
└── _execute_simulation(config)


StateManager
├── record_simulation(state)
├── find_reusable_simulation(config)
├── log_query(query, vcols, sims)
├── _check_coverage_overlap(config, stored)
└── _dict_to_state(data)
```

This architecture provides:
- **Modularity**: Clean separation of concerns
- **Extensibility**: Easy to add new simulators
- **Scalability**: Parallel execution support
- **Efficiency**: Result reuse and optimization
- **Transparency**: Virtual columns appear as regular columns
