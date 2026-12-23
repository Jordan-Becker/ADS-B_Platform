# Test builds

The Beta 4.3 workflows on `beta4-linux-test` use read-only repository permissions. They upload temporary test archives. No push to this branch publishes a release or updates main.

- [Linux and WSL](beta4.yml) runs on changes to the Linux package, tests or shared inputs. It builds x86-64 and ARM64 packages, checks the Windows launcher with a WSL stand-in and runs unprivileged Linux simulations. The final package archives expire in 30 days.
- [Pi 3 B+](pi3-test.yml) runs when image inputs change. Its ARM64 builder checks the operating system, exercises the dashboard with local simulated frames and removes test state. The image and source archive expire in 14 days.

Hardware verification remains separate. Read [the test guide](../../README.md) before using either build.

The [source workflow](source.yml) checks project-structure and main. Its one-time Beta 4.3 job requires a matching test tree and successful Linux and Pi runs. It publishes the setup ZIP and verified Pi assets together with their sources and checksums.
