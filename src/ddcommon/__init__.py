"""ddcommon: the base shared by the apps of this repository (the graph builder and the Viewer).

The window, the token authentication, the ports, the log, starting and killing
the child processes, and listing the input Parquet files. Nothing here imports
an app's package; the apps pass their own values (names, file names, commands).
"""
