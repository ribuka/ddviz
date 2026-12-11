"""ddcommon: the base of the app, kept apart from its own package, ddviz.

The window, the token authentication, the ports, the log, starting and killing
the child processes, and listing the input Parquet files. Nothing here imports
the app's package; the app passes its own values (names, file names, commands).
"""
