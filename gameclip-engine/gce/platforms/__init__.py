"""Real platform clients. Everything here makes genuine network calls.

Nothing in this package is reached while DRY_RUN is on: `publish.adapter_for`
hands back `DryRunAdapter` in that case and these modules are never imported.
They are written against the stdlib only, so adding them costs nothing and
pulls in no new dependency.
"""
