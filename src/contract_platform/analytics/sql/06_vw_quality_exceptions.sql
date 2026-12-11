CREATE OR REPLACE VIEW vw_quality_exceptions AS
SELECT
    CAST(pipeline_run_id AS VARCHAR) AS pipeline_run_id,
    CAST(batch_id AS VARCHAR) AS source_snapshot_id,
    CAST(layer AS VARCHAR) AS layer,
    CAST(entity AS VARCHAR) AS entity,
    CAST(exception_file AS VARCHAR) AS exception_file,
    CAST(business_key_type AS VARCHAR) AS business_key_type,
    CAST(business_key AS VARCHAR) AS business_key,
    CAST(exception_cause AS VARCHAR) AS exception_cause,
    CAST(source_file AS VARCHAR) AS source_file,
    CAST(source_row_number AS BIGINT) AS source_row_number,
    CAST(load_date AS DATE) AS load_date,
    CAST(source_batch_id AS VARCHAR) AS source_batch_id
FROM src_quality_exceptions;
