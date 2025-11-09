-- GenIE SQL Query Examples for Wildfire Smoke Dispersion Analysis
-- These queries demonstrate the power of virtual columns and integrated simulation

-- ============================================================================
-- BASIC QUERIES
-- ============================================================================

-- Query 1: Current smoke concentrations at all monitoring stations
-- Virtual column: smoke_dispersion.concentration (computed by HYSPLIT)
SELECT 
    s.station_name,
    s.station_type,
    AVG(d.concentration) as avg_concentration,
    MAX(d.concentration) as peak_concentration,
    COUNT(*) as measurement_count
FROM monitoring_stations s
JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
WHERE d.timestamp >= NOW() - INTERVAL '24 hours'
  AND s.active = true
GROUP BY s.station_id, s.station_name, s.station_type
ORDER BY avg_concentration DESC;


-- Query 2: Stations with unhealthy air quality (EPA threshold: 35 μg/m³)
SELECT 
    s.station_name,
    ST_X(s.location) as longitude,
    ST_Y(s.location) as latitude,
    AVG(d.concentration) as avg_concentration,
    CASE 
        WHEN AVG(d.concentration) <= 12 THEN 'Good'
        WHEN AVG(d.concentration) <= 35.4 THEN 'Moderate'
        WHEN AVG(d.concentration) <= 55.4 THEN 'Unhealthy for Sensitive Groups'
        WHEN AVG(d.concentration) <= 150.4 THEN 'Unhealthy'
        WHEN AVG(d.concentration) <= 250.4 THEN 'Very Unhealthy'
        ELSE 'Hazardous'
    END as air_quality_category
FROM monitoring_stations s
JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
WHERE d.timestamp >= NOW() - INTERVAL '12 hours'
GROUP BY s.station_id, s.station_name, s.location
HAVING AVG(d.concentration) > 35
ORDER BY avg_concentration DESC;


-- ============================================================================
-- MULTI-SIMULATOR QUERIES
-- ============================================================================

-- Query 3: Fire impact analysis (combines WRF-SFIRE and HYSPLIT)
-- Virtual columns: 
--   - fire_emissions.emission_rate (WRF-SFIRE)
--   - smoke_dispersion.concentration (HYSPLIT)
SELECT 
    fe.fire_name,
    ST_X(fe.location) as fire_lon,
    ST_Y(fe.location) as fire_lat,
    fe.emission_rate,
    fe.fire_intensity,
    COUNT(DISTINCT ms.station_id) as affected_stations,
    AVG(sd.concentration) as avg_smoke_concentration,
    MAX(sd.concentration) as peak_smoke_concentration
FROM fire_emissions fe
JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
JOIN monitoring_stations ms ON ST_DWithin(sd.grid_cell, ms.location, 0.05)
WHERE fe.start_time >= NOW() - INTERVAL '48 hours'
  AND sd.timestamp >= NOW() - INTERVAL '24 hours'
GROUP BY fe.fire_id, fe.fire_name, fe.location, fe.emission_rate, fe.fire_intensity
ORDER BY peak_smoke_concentration DESC;


-- Query 4: Population exposure assessment
-- Find fires affecting populated areas with high smoke concentrations
SELECT 
    fe.fire_name,
    fe.start_time,
    fe.emission_rate,
    COUNT(DISTINCT ms.station_id) as monitoring_stations_affected,
    AVG(sd.concentration) FILTER (WHERE sd.concentration > 35) as avg_unhealthy_concentration,
    MAX(sd.concentration) as worst_concentration,
    ST_Distance(fe.location::geography, ms.location::geography) / 1000 as distance_km
FROM fire_emissions fe
JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
JOIN monitoring_stations ms ON ST_DWithin(sd.grid_cell, ms.location, 0.02)
WHERE fe.start_time >= NOW() - INTERVAL '72 hours'
  AND ms.active = true
GROUP BY fe.fire_id, fe.fire_name, fe.start_time, fe.emission_rate, fe.location, ms.location
HAVING MAX(sd.concentration) > 35
ORDER BY worst_concentration DESC;


-- ============================================================================
-- SPATIAL ANALYSIS QUERIES
-- ============================================================================

-- Query 5: Smoke plume extent for active fires
-- Identify the spatial extent of smoke dispersion from each fire
SELECT 
    fe.fire_name,
    ST_Envelope(ST_Collect(sd.grid_cell)) as smoke_extent_bbox,
    ST_Area(ST_ConvexHull(ST_Collect(sd.grid_cell))::geography) / 1000000 as affected_area_km2,
    COUNT(*) as grid_cells_affected,
    AVG(sd.concentration) as avg_concentration
FROM fire_emissions fe
JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
WHERE fe.start_time >= NOW() - INTERVAL '24 hours'
  AND sd.concentration > 10  -- Significant concentration threshold
GROUP BY fe.fire_id, fe.fire_name
ORDER BY affected_area_km2 DESC;


-- Query 6: Downwind monitoring stations
-- Find stations in the direction of smoke transport
SELECT 
    fe.fire_name,
    ms.station_name,
    ST_Azimuth(fe.location, ms.location) * 180 / PI() as bearing_degrees,
    ST_Distance(fe.location::geography, ms.location::geography) / 1000 as distance_km,
    AVG(sd.concentration) as avg_concentration,
    MAX(sd.concentration) as peak_concentration
FROM fire_emissions fe
CROSS JOIN monitoring_stations ms
JOIN smoke_dispersion sd ON (
    fe.fire_id = sd.source_fire_id AND 
    ST_DWithin(ms.location, sd.grid_cell, 0.01)
)
WHERE fe.start_time >= NOW() - INTERVAL '48 hours'
  AND ms.active = true
GROUP BY fe.fire_id, fe.fire_name, fe.location, ms.station_id, ms.station_name, ms.location
HAVING AVG(sd.concentration) > 25
ORDER BY fe.fire_name, distance_km;


-- ============================================================================
-- TEMPORAL ANALYSIS QUERIES
-- ============================================================================

-- Query 7: Hourly concentration trends at key stations
-- Track how smoke concentration changes over time
SELECT 
    s.station_name,
    date_trunc('hour', d.timestamp) as hour,
    AVG(d.concentration) as avg_concentration,
    STDDEV(d.concentration) as concentration_variability,
    COUNT(*) as samples
FROM monitoring_stations s
JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
WHERE d.timestamp >= NOW() - INTERVAL '48 hours'
  AND s.station_name IN ('Irvine - UCI', 'Los Angeles - Downtown', 'Riverside - Main')
GROUP BY s.station_name, date_trunc('hour', d.timestamp)
ORDER BY s.station_name, hour;


-- Query 8: Peak concentration timing
-- Find when each station experienced maximum smoke concentration
SELECT 
    s.station_name,
    d.timestamp as peak_time,
    d.concentration as peak_concentration,
    LAG(d.concentration) OVER (PARTITION BY s.station_id ORDER BY d.timestamp) as prev_concentration,
    d.concentration - LAG(d.concentration) OVER (PARTITION BY s.station_id ORDER BY d.timestamp) as concentration_change
FROM monitoring_stations s
JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
WHERE d.timestamp >= NOW() - INTERVAL '24 hours'
  AND s.active = true
QUALIFY d.concentration = MAX(d.concentration) OVER (PARTITION BY s.station_id)
ORDER BY peak_concentration DESC;


-- ============================================================================
-- FORECASTING QUERIES
-- ============================================================================

-- Query 9: 24-hour smoke forecast by station
-- Predict air quality for the next 24 hours
SELECT 
    s.station_name,
    date_trunc('hour', d.timestamp) as forecast_hour,
    AVG(d.concentration) as predicted_concentration,
    CASE 
        WHEN AVG(d.concentration) <= 12 THEN 'Good'
        WHEN AVG(d.concentration) <= 35.4 THEN 'Moderate'
        WHEN AVG(d.concentration) <= 55.4 THEN 'Unhealthy for Sensitive'
        WHEN AVG(d.concentration) <= 150.4 THEN 'Unhealthy'
        WHEN AVG(d.concentration) <= 250.4 THEN 'Very Unhealthy'
        ELSE 'Hazardous'
    END as forecast_aqi_category
FROM monitoring_stations s
CROSS JOIN smoke_dispersion d
WHERE ST_DWithin(s.location, d.grid_cell, 0.01)
  AND d.timestamp BETWEEN NOW() AND NOW() + INTERVAL '24 hours'
  AND s.active = true
GROUP BY s.station_id, s.station_name, date_trunc('hour', d.timestamp)
ORDER BY s.station_name, forecast_hour;


-- Query 10: Alert generation for unhealthy forecasts
-- Identify when and where air quality will exceed thresholds
SELECT 
    s.station_name,
    s.location,
    MIN(d.timestamp) as alert_start_time,
    MAX(d.timestamp) as alert_end_time,
    AVG(d.concentration) as avg_concentration,
    MAX(d.concentration) as peak_concentration,
    COUNT(*) as hours_unhealthy
FROM monitoring_stations s
JOIN smoke_dispersion d ON ST_DWithin(s.location, d.grid_cell, 0.01)
WHERE d.timestamp BETWEEN NOW() AND NOW() + INTERVAL '48 hours'
  AND d.concentration > 55.4  -- Unhealthy for Sensitive Groups
GROUP BY s.station_id, s.station_name, s.location
HAVING COUNT(*) >= 3  -- At least 3 hours of unhealthy conditions
ORDER BY peak_concentration DESC;


-- ============================================================================
-- EVACUATION AND PLANNING QUERIES
-- ============================================================================

-- Query 11: Safe zones identification
-- Find areas with consistently low smoke concentrations
SELECT 
    ST_X(grid_cell) as longitude,
    ST_Y(grid_cell) as latitude,
    AVG(concentration) as avg_concentration,
    MAX(concentration) as max_concentration,
    STDDEV(concentration) as concentration_stability
FROM smoke_dispersion
WHERE timestamp >= NOW() - INTERVAL '12 hours'
GROUP BY grid_cell
HAVING MAX(concentration) < 12  -- Always "Good" AQI
   AND STDDEV(concentration) < 5  -- Stable conditions
ORDER BY avg_concentration
LIMIT 100;


-- Query 12: Evacuation route analysis
-- Assess smoke exposure along potential evacuation routes
WITH route_points AS (
    -- Define route as series of points
    SELECT generate_series(1, 10) as point_id,
           ST_MakeLine(
               ST_MakePoint(-117.9, 33.7),
               ST_MakePoint(-117.7, 33.6)
           ) as route_line
)
SELECT 
    rp.point_id,
    ST_LineInterpolatePoint(rp.route_line, rp.point_id::float / 10) as route_point,
    AVG(sd.concentration) as avg_smoke_concentration,
    MAX(sd.concentration) as max_smoke_concentration
FROM route_points rp
CROSS JOIN smoke_dispersion sd
WHERE ST_DWithin(
    ST_LineInterpolatePoint(rp.route_line, rp.point_id::float / 10),
    sd.grid_cell,
    0.01
)
  AND sd.timestamp >= NOW() - INTERVAL '6 hours'
GROUP BY rp.point_id, route_point
ORDER BY rp.point_id;


-- ============================================================================
-- AGGREGATION AND STATISTICS QUERIES
-- ============================================================================

-- Query 13: Regional air quality summary
-- Aggregate statistics by geographic region
SELECT 
    CASE 
        WHEN ST_Y(sd.grid_cell) > 34.0 THEN 'North'
        WHEN ST_Y(sd.grid_cell) < 33.5 THEN 'South'
        ELSE 'Central'
    END as region,
    COUNT(DISTINCT sd.grid_cell) as grid_cells,
    AVG(sd.concentration) as avg_concentration,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY sd.concentration) as median_concentration,
    PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY sd.concentration) as p95_concentration,
    MAX(sd.concentration) as max_concentration
FROM smoke_dispersion sd
WHERE sd.timestamp >= NOW() - INTERVAL '24 hours'
GROUP BY region
ORDER BY avg_concentration DESC;


-- Query 14: Fire severity ranking
-- Rank fires by their smoke impact
SELECT 
    fe.fire_name,
    fe.start_time,
    fe.emission_rate,
    fe.fire_intensity,
    COUNT(DISTINCT sd.grid_cell) as smoke_footprint_cells,
    AVG(sd.concentration) as avg_smoke_concentration,
    SUM(CASE WHEN sd.concentration > 35 THEN 1 ELSE 0 END) as unhealthy_cells,
    RANK() OVER (ORDER BY AVG(sd.concentration) DESC) as severity_rank
FROM fire_emissions fe
JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
WHERE fe.start_time >= NOW() - INTERVAL '7 days'
GROUP BY fe.fire_id, fe.fire_name, fe.start_time, fe.emission_rate, fe.fire_intensity
ORDER BY severity_rank;


-- ============================================================================
-- ADVANCED ANALYTICS QUERIES
-- ============================================================================

-- Query 15: Correlation between fire intensity and smoke impact
-- Analyze relationship between fire characteristics and downwind effects
SELECT 
    CASE 
        WHEN fe.fire_intensity < 1000 THEN 'Low Intensity'
        WHEN fe.fire_intensity < 5000 THEN 'Medium Intensity'
        ELSE 'High Intensity'
    END as intensity_category,
    COUNT(DISTINCT fe.fire_id) as fire_count,
    AVG(fe.emission_rate) as avg_emission_rate,
    AVG(sd.concentration) as avg_smoke_concentration,
    MAX(sd.concentration) as max_smoke_concentration,
    AVG(ST_Distance(fe.location::geography, sd.grid_cell::geography)) / 1000 as avg_dispersion_distance_km
FROM fire_emissions fe
JOIN smoke_dispersion sd ON fe.fire_id = sd.source_fire_id
WHERE fe.start_time >= NOW() - INTERVAL '72 hours'
  AND sd.concentration > 5
GROUP BY intensity_category
ORDER BY intensity_category;


-- ============================================================================
-- NOTES ON USING THESE QUERIES
-- ============================================================================

-- Virtual Column Behavior:
-- - When you query 'concentration' or 'emission_rate', GenIE automatically
--   invokes the appropriate simulators if data doesn't exist
-- - First execution may take minutes (running simulators)
-- - Subsequent executions are fast (cached results)
-- - Use hints to control simulation parameters:
--   WITH HINT (spatial_res='0.01', temporal_res='1.0', particle_count='5000')

-- Performance Tips:
-- 1. Start with coarse resolution for overview
-- 2. Add spatial/temporal filters to limit simulation extent
-- 3. Use HAVING clauses to filter after aggregation
-- 4. Leverage spatial indexes (already created)
-- 5. Check genie_simulation_history for cached results

-- Example with hints (Python/GenIE):
-- genie.execute_query(query, hints={
--     'spatial_res': 0.02,
--     'temporal_res': 1.0,
--     'particle_count': 3000,
--     'quality_threshold': 0.95
-- })
