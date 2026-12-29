# Builds and releases

[Linux and WSL checks](beta4.yml) run on the preview and release branches. They exercise x86-64 and ARM64 packages, browser behavior, Windows launcher routing with a WSL stand-in, and Linux simulations. The offline developer builds expire after 30 days. The [monitor workflow](cloudflare45.yml) uses fixtures and a local emulator without deploying to Cloudflare.

[Source checks](source.yml) build and open the setup ZIP. The one-time Beta 4.5 release job requires a merge into main from the reviewed 4.3 commit, an identical candidate tree and successful checks on the candidate SHA. It publishes the tested Linux and WSL ZIP and SHA-256 manifest, then checks public downloads without credentials.

The separate [Pi 3 B+ workflow](pi3-test.yml) builds an experimental Beta 4.3 test image. It is independent of Linux and WSL releases. Physical boot and reception require separate hardware testing.
