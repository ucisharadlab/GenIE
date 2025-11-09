"""
GenIE: Generator-Driven Iterative Data Exploration
Core Orchestrator Module

This module provides the main orchestration logic for GenIE, managing
simulator adapters, query execution, and state management.
"""

import psycopg2
from psycopg2.extras import RealDictCursor
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import json
import logging
from abc import ABC, abstractmethod

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ExecutionMode(Enum):
    """Execution modes for simulator adapters"""
    ONE_TIME = "one_time"
    ITERATIVE = "iterative"


@dataclass
class SimulationConfig:
    """Configuration for a simulation run"""
    simulator_name: str
    parameters: Dict[str, Any]
    spatial_extent: Optional[Tuple[float, float, float, float]] = None  # (min_lon, min_lat, max_lon, max_lat)
    temporal_extent: Optional[Tuple[datetime, datetime]] = None  # (start_time, end_time)
    execution_mode: ExecutionMode = ExecutionMode.ONE_TIME
    quality_threshold: float = 0.95
    max_runtime_seconds: Optional[int] = None


@dataclass
class SimulationState:
    """Track state of executed simulations"""
    simulation_id: str
    config: SimulationConfig
    status: str  # 'pending', 'running', 'completed', 'failed'
    execution_time: Optional[float] = None
    accuracy_estimate: Optional[float] = None
    output_tables: List[str] = field(default_factory=list)
    spatial_coverage: Optional[Dict] = None
    temporal_coverage: Optional[Dict] = None
    created_at: datetime = field(default_factory=datetime.now)
    completed_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class SimulatorAdapter(ABC):
    """
    Abstract base class for simulator adapters.
    Each simulator must implement this interface.
    """
    
    def __init__(self, name: str, db_connection):
        self.name = name
        self.db_connection = db_connection
        self.execution_history = []
    
    @abstractmethod
    def configure(self, config: SimulationConfig) -> bool:
        """
        Configure the simulator with given parameters.
        Returns True if configuration is valid.
        """
        pass
    
    @abstractmethod
    def execute(self, config: SimulationConfig) -> SimulationState:
        """
        Execute the simulator with the given configuration.
        Returns SimulationState with results.
        """
        pass
    
    @abstractmethod
    def get_parameter_bounds(self) -> Dict[str, Tuple[Any, Any]]:
        """
        Return valid bounds for each parameter.
        Used for optimization and validation.
        """
        pass
    
    @abstractmethod
    def estimate_runtime(self, config: SimulationConfig) -> float:
        """
        Estimate runtime in seconds for given configuration.
        """
        pass
    
    @abstractmethod
    def estimate_accuracy(self, config: SimulationConfig) -> float:
        """
        Estimate result accuracy (0-1) for given configuration.
        Higher resolution typically means higher accuracy.
        """
        pass
    
    @abstractmethod
    def parse_results(self, output_path: str) -> List[Dict[str, Any]]:
        """
        Parse simulator output and return structured data.
        """
        pass
    
    @abstractmethod
    def load_results(self, results: List[Dict[str, Any]], table_name: str) -> bool:
        """
        Load parsed results into database table.
        """
        pass


class StateManager:
    """
    Manages simulation execution state and history.
    Tracks what has been computed and enables result reuse.
    """
    
    def __init__(self, db_connection):
        self.db_connection = db_connection
        self._initialize_state_tables()
    
    def _initialize_state_tables(self):
        """Create tables for tracking simulation state"""
        with self.db_connection.cursor() as cur:
            # Simulation execution history
            cur.execute("""
                CREATE TABLE IF NOT EXISTS genie_simulation_history (
                    simulation_id VARCHAR(255) PRIMARY KEY,
                    simulator_name VARCHAR(100) NOT NULL,
                    config JSONB NOT NULL,
                    status VARCHAR(50) NOT NULL,
                    execution_time FLOAT,
                    accuracy_estimate FLOAT,
                    output_tables TEXT[],
                    spatial_coverage JSONB,
                    temporal_coverage JSONB,
                    created_at TIMESTAMP DEFAULT NOW(),
                    completed_at TIMESTAMP,
                    metadata JSONB
                );
            """)
            
            # Parameter performance tracking
            cur.execute("""
                CREATE TABLE IF NOT EXISTS genie_parameter_performance (
                    id SERIAL PRIMARY KEY,
                    simulator_name VARCHAR(100) NOT NULL,
                    parameters JSONB NOT NULL,
                    execution_time FLOAT NOT NULL,
                    accuracy FLOAT,
                    query_pattern VARCHAR(255),
                    recorded_at TIMESTAMP DEFAULT NOW()
                );
            """)
            
            # Query log
            cur.execute("""
                CREATE TABLE IF NOT EXISTS genie_query_log (
                    query_id SERIAL PRIMARY KEY,
                    query_text TEXT NOT NULL,
                    virtual_columns TEXT[],
                    simulators_invoked TEXT[],
                    execution_time FLOAT,
                    result_quality FLOAT,
                    submitted_at TIMESTAMP DEFAULT NOW()
                );
            """)
            
            self.db_connection.commit()
            logger.info("State management tables initialized")
    
    def record_simulation(self, state: SimulationState):
        """Record a simulation execution"""
        with self.db_connection.cursor() as cur:
            cur.execute("""
                INSERT INTO genie_simulation_history 
                (simulation_id, simulator_name, config, status, execution_time, 
                 accuracy_estimate, output_tables, spatial_coverage, temporal_coverage,
                 created_at, completed_at, metadata)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (simulation_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    execution_time = EXCLUDED.execution_time,
                    accuracy_estimate = EXCLUDED.accuracy_estimate,
                    completed_at = EXCLUDED.completed_at
            """, (
                state.simulation_id,
                state.config.simulator_name,
                json.dumps(state.config.__dict__, default=str),
                state.status,
                state.execution_time,
                state.accuracy_estimate,
                state.output_tables,
                json.dumps(state.spatial_coverage) if state.spatial_coverage else None,
                json.dumps(state.temporal_coverage) if state.temporal_coverage else None,
                state.created_at,
                state.completed_at,
                json.dumps(state.metadata)
            ))
            self.db_connection.commit()
    
    def find_reusable_simulation(self, config: SimulationConfig) -> Optional[SimulationState]:
        """
        Find a previously executed simulation that can be reused.
        Checks for matching or overlapping spatial/temporal coverage with sufficient quality.
        """
        with self.db_connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT * FROM genie_simulation_history
                WHERE simulator_name = %s
                  AND status = 'completed'
                  AND accuracy_estimate >= %s
                ORDER BY created_at DESC
                LIMIT 10
            """, (config.simulator_name, config.quality_threshold))
            
            candidates = cur.fetchall()
            
            # Check for spatial/temporal overlap
            for candidate in candidates:
                stored_config = json.loads(candidate['config'])
                
                # Simple overlap check - can be made more sophisticated
                if self._check_coverage_overlap(config, stored_config):
                    logger.info(f"Found reusable simulation: {candidate['simulation_id']}")
                    return self._dict_to_state(candidate)
            
            return None
    
    def _check_coverage_overlap(self, config: SimulationConfig, stored_config: dict) -> bool:
        """Check if stored simulation covers requested config"""
        # Simplified overlap check
        # In production, would need more sophisticated spatial/temporal overlap logic
        if config.spatial_extent and stored_config.get('spatial_extent'):
            # Check if stored extent contains requested extent
            stored_ext = stored_config['spatial_extent']
            req_ext = config.spatial_extent
            if (stored_ext[0] <= req_ext[0] and stored_ext[1] <= req_ext[1] and
                stored_ext[2] >= req_ext[2] and stored_ext[3] >= req_ext[3]):
                return True
        return False
    
    def _dict_to_state(self, data: dict) -> SimulationState:
        """Convert database record to SimulationState"""
        config_dict = json.loads(data['config'])
        config = SimulationConfig(**config_dict)
        
        return SimulationState(
            simulation_id=data['simulation_id'],
            config=config,
            status=data['status'],
            execution_time=data['execution_time'],
            accuracy_estimate=data['accuracy_estimate'],
            output_tables=data['output_tables'] or [],
            spatial_coverage=json.loads(data['spatial_coverage']) if data['spatial_coverage'] else None,
            temporal_coverage=json.loads(data['temporal_coverage']) if data['temporal_coverage'] else None,
            created_at=data['created_at'],
            completed_at=data['completed_at'],
            metadata=json.loads(data['metadata']) if data['metadata'] else {}
        )
    
    def log_query(self, query_text: str, virtual_columns: List[str], 
                  simulators: List[str], execution_time: float):
        """Log a query execution for learning"""
        with self.db_connection.cursor() as cur:
            cur.execute("""
                INSERT INTO genie_query_log 
                (query_text, virtual_columns, simulators_invoked, execution_time)
                VALUES (%s, %s, %s, %s)
            """, (query_text, virtual_columns, simulators, execution_time))
            self.db_connection.commit()


class GenIEOrchestrator:
    """
    Main orchestrator for GenIE system.
    Manages simulator adapters, query execution, and optimization.
    """
    
    def __init__(self, db_config: Dict[str, str]):
        """
        Initialize GenIE orchestrator.
        
        Args:
            db_config: Database connection parameters
        """
        self.db_connection = psycopg2.connect(**db_config)
        self.state_manager = StateManager(self.db_connection)
        self.adapters: Dict[str, SimulatorAdapter] = {}
        self.virtual_columns: Dict[str, Dict[str, str]] = {}  # table -> {column -> simulator}
        
        logger.info("GenIE orchestrator initialized")
    
    def register_simulator(self, adapter: SimulatorAdapter):
        """Register a simulator adapter"""
        self.adapters[adapter.name] = adapter
        logger.info(f"Registered simulator: {adapter.name}")
    
    def register_virtual_column(self, table: str, column: str, simulator: str):
        """
        Register a virtual column that will be computed by a simulator.
        
        Args:
            table: Table name
            column: Column name
            simulator: Simulator name that computes this column
        """
        if table not in self.virtual_columns:
            self.virtual_columns[table] = {}
        self.virtual_columns[table][column] = simulator
        logger.info(f"Registered virtual column: {table}.{column} -> {simulator}")
    
    def execute_query(self, query: str, hints: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """
        Execute a query, invoking simulators as needed for virtual columns.
        
        Args:
            query: SQL query string
            hints: Optional hints for simulation parameters
            
        Returns:
            Query results
        """
        start_time = datetime.now()
        
        # Parse query to identify virtual columns
        virtual_cols_needed = self._identify_virtual_columns(query)
        
        if not virtual_cols_needed:
            # No virtual columns, execute directly
            with self.db_connection.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query)
                return cur.fetchall()
        
        # Determine which simulators need to run
        simulators_needed = self._determine_simulators(virtual_cols_needed)
        
        # Create simulation configs
        configs = self._create_simulation_configs(
            simulators_needed, query, hints
        )
        
        # Execute simulations
        for config in configs:
            self._execute_simulation(config)
        
        # Now execute the original query
        with self.db_connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query)
            results = cur.fetchall()
        
        # Log query execution
        execution_time = (datetime.now() - start_time).total_seconds()
        self.state_manager.log_query(
            query, list(virtual_cols_needed.keys()), 
            list(simulators_needed), execution_time
        )
        
        logger.info(f"Query executed in {execution_time:.2f}s")
        return results
    
    def _identify_virtual_columns(self, query: str) -> Dict[str, str]:
        """
        Identify virtual columns referenced in query.
        Returns dict of {column_name: simulator_name}
        """
        # Simplified parsing - in production would use SQL parser
        virtual_cols = {}
        query_lower = query.lower()
        
        for table, columns in self.virtual_columns.items():
            if table.lower() in query_lower:
                for col, simulator in columns.items():
                    if col.lower() in query_lower:
                        virtual_cols[f"{table}.{col}"] = simulator
        
        return virtual_cols
    
    def _determine_simulators(self, virtual_columns: Dict[str, str]) -> set:
        """Determine unique simulators needed"""
        return set(virtual_columns.values())
    
    def _create_simulation_configs(self, simulators: set, query: str, 
                                   hints: Optional[Dict[str, Any]]) -> List[SimulationConfig]:
        """
        Create simulation configurations based on query and hints.
        This is where parameter optimization happens.
        """
        configs = []
        
        for simulator_name in simulators:
            adapter = self.adapters[simulator_name]
            
            # Extract spatial/temporal extent from query
            spatial_extent, temporal_extent = self._extract_query_extent(query)
            
            # Start with default parameters or hints
            parameters = hints.copy() if hints else {}
            
            # Apply learned optimizations
            optimized_params = self._optimize_parameters(
                simulator_name, spatial_extent, temporal_extent, parameters
            )
            
            config = SimulationConfig(
                simulator_name=simulator_name,
                parameters=optimized_params,
                spatial_extent=spatial_extent,
                temporal_extent=temporal_extent
            )
            
            configs.append(config)
        
        return configs
    
    def _extract_query_extent(self, query: str) -> Tuple[Optional[Tuple], Optional[Tuple]]:
        """
        Extract spatial and temporal extents from query WHERE clauses.
        Simplified version - production would use SQL parser.
        """
        # Would parse actual WHERE clauses
        # For now, return None to indicate full extent
        return None, None
    
    def _optimize_parameters(self, simulator_name: str, spatial_extent, 
                            temporal_extent, base_params: Dict) -> Dict:
        """
        Optimize simulator parameters based on learned performance.
        This implements the self-driving aspect of GenIE.
        """
        adapter = self.adapters[simulator_name]
        
        # Get parameter bounds
        bounds = adapter.get_parameter_bounds()
        
        # Start with base parameters
        params = base_params.copy()
        
        # Apply defaults for missing parameters
        for param_name, (min_val, max_val) in bounds.items():
            if param_name not in params:
                # Use medium resolution as default
                if isinstance(min_val, (int, float)):
                    params[param_name] = (min_val + max_val) / 2
                else:
                    params[param_name] = min_val
        
        # TODO: Query performance history to learn optimal parameters
        # This would use the genie_parameter_performance table
        
        return params
    
    def _execute_simulation(self, config: SimulationConfig):
        """
        Execute a simulation, checking for reusable results first.
        """
        adapter = self.adapters[config.simulator_name]
        
        # Check if we can reuse existing simulation
        existing_state = self.state_manager.find_reusable_simulation(config)
        
        if existing_state:
            logger.info(f"Reusing simulation: {existing_state.simulation_id}")
            return existing_state
        
        # Execute new simulation
        logger.info(f"Executing new simulation: {config.simulator_name}")
        state = adapter.execute(config)
        
        # Record in state manager
        self.state_manager.record_simulation(state)
        
        return state
    
    def close(self):
        """Clean up resources"""
        self.db_connection.close()
        logger.info("GenIE orchestrator closed")


def create_genie_instance(db_config: Dict[str, str]) -> GenIEOrchestrator:
    """
    Factory function to create a configured GenIE instance.
    
    Args:
        db_config: Database connection parameters
        
    Returns:
        Configured GenIEOrchestrator
    """
    return GenIEOrchestrator(db_config)
