# Source checks and first beta

The source workflow tests the application on pushes to the development and main branches. Its separate publishing job is limited to the original beta push from the recorded starting commit on the development branch. It packages only the checked commit, publishes a prerelease with a SHA-256 checksum and leaves the default branch in place. Subsequent ordinary pushes run checks only.
