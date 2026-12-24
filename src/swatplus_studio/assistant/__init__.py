"""What SWAT+ Studio gives its AI assistant (SWAT+ai, :mod:`swatplus_ai`).

The harness never reads a project: the Studio writes the context it
needs as text (the project's summary, settings, record and status, the
app's screens) and implements the tools it may call. This package holds
those writers; the requests, their instructions and the providers are
the harness's.
"""
