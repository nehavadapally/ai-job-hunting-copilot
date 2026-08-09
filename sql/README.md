# Lakebase schema setup

Run the SQL files in numerical order in the Lakebase SQL editor:

1. `01_setup_profiles.sql`
2. `02_setup_job_postings.sql`
3. `03_setup_job_embeddings.sql`
4. `04_setup_application_tables.sql`
5. `05_setup_ingestion_and_traces.sql`

The embedding model is `sentence-transformers/all-MiniLM-L6-v2`, so vector
columns use `VECTOR(384)`. Change the schema and all app settings together if
you choose another model.
