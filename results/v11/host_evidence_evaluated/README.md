# Host-side evidence for the performance tables

Copies of the records that `analysis/v11/make_perf_tables.py` reads from the authors' raw-results folder: host monitor
samples (every 5 s; every 10 s in the
first file), guarded-run provenance and guest monitors, and the synchronous-commit call log. The script uses the
originals when that folder exists and these copies otherwise, so Table S66 and its flags can be regenerated from the
repository alone.
