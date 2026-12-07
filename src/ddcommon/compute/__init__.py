"""What the child processes of both apps share: building polars expressions.

Only the child processes import this subpackage: everything here imports
polars. It imports nothing but `ddcommon.shared`.
"""
