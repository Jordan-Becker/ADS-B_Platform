**[Download the Beta 4.3 setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.3/ADS-B-Platform-Beta-4.3-Setup.zip)** for Windows with WSL 2 or Linux. Extract the whole folder. Open **Setup-Windows.cmd** on Windows or **Setup-Linux.sh** in a Linux terminal. [Installation guide](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/linux/README.md)

You can start without a radio. Select **Open the dashboard without a receiver** to browse empty pages. The wizard uses live reception when you connect a radio.

### What changed

- Select up to seven feeder networks together. External networks still require their own clients.
- Community Sharing is preselected for new USB and Pi installs. Keep it and choose a nickname for the maintainer’s private dashboard, or turn it off. [What is shared](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/docs/feeding.md)
- Search full aircraft and airline rankings, browse results beyond rank 20 and find cards using recent flight information.

### Experimental Raspberry Pi 3 B+ image

Download the **.img.xz**, **First-boot.txt**, **SHA256SUMS** and, for Windows, **Prepare-Card.cmd**. [Follow the Pi instructions](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/image/README.md). Use a spare card, as flashing erases it. Keep **Receiver-source-and-notices.tar.xz**, **Build.txt** and **OS-packages.tsv** with the image when sharing it. [Component licenses and sources](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/docs/component-licenses.md)

Hardware testing is pending. Please [report your results](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml) without private station information.
