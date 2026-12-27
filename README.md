# fybot
Automation and accessory handling for the Fuck Yeah machine.

## Install on Raspberry Pi

Stop any programs running under the old launchers first. Run the installer as
the regular account you use for both the desktop and SSH, from the checkout
you plan to keep. That account needs access to the attached devices. On a
fresh Pi you may need `sudo apt install python3-venv swig lgpio python3-gpiozero`.
Configure `local_config.yaml` using `local_config.yaml.example`.

```sh
./install-service.sh
systemctl status fybot.service
./cli.sh --status
```

The installer prepares the virtual environment and uses sudo to install and
enable a system unit running as your account. It starts idle at boot and after
a service failure. It never automatically resumes hardware activity. The
local socket in `/run/fybot` is private to that account.

## Run and reconnect

Open `./launcher.sh` for the touchscreen selector. Load Config reads a YAML
file containing the program name and settings. Closing the window, losing X11
or ending an SSH session leaves a normal run active. Open the launcher again
to see the running program, settings and elapsed time, or press Stop.
Manual IO tests stay local to the GUI and stop on normal window close.
An exclusive lock prevents overlapping runs and IO tests.

```sh
./cli.sh --generate-config SequentialPatterns > example.yml
# Review the settings and check connected equipment before starting.
./cli.sh --config example.yml           # start and follow the log
./cli.sh --config example.yml --detach  # alternative start, return immediately
./cli.sh --status
./cli.sh --attach                       # replay the active log and follow it
./cli.sh --stop
```

Ctrl+C while following requests a stop. Use `--detach` when starting if you
want to return to the prompt without stopping. Check `--status` after a
disconnect or timeout before retrying a command. A stopping program retains
the hardware lock through cleanup. Keep an independent hardware stop available
when the screen or network is unavailable.

Run logs are in `logs/`. Inspect service output with
`sudo journalctl -u fybot.service -f`. For code updates, stop the program,
wait for cleanup, then run `sudo systemctl restart fybot.service`. Rerun the
installer if you move the checkout or change the unit. Service shutdown asks
the program to stop and systemd allows up to 60 seconds before forced termination.

## To add your own programs
In the programs/ directory, add a new class that inherits from program_elements.program.Program. Fill out the PARAMETERS variable with configurable inputs, and implement the run() method, using the handlers, program_elements, and outputs as building blocks. Your program should look for self.main_stop_event as a shutdown signal, or override stop() to provide a different signal. Look at programs/risky_mercy.py as an example program that uses all of the building blocks so far.

## To add support for additional devices
Any pump or tens unit that you can code to implement pump_protocol or tens_protocol should be easy to swap into any existing program. Many stepper drivers come with manufacturer provided code, and some tens units (like other ErosTek devices) have existing third-party drivers.
For other types of devices, try to create a reasonable protocol for the device type and code your scenarios against that, so that others can reuse them.

## Kodi media output

Enable HTTP control in Kodi under Settings → Services → Control. Supply the
server URL and credentials from your local configuration. Files and URLs must
be accessible to Kodi. The Pi sends commands only.

```python
from outputs.media.media_kodi import MediaKodi
from outputs.media_protocol import Media

player: Media = MediaKodi("http://kodi.local:8080", username=user, password=password)
player.play_file("smb://nas/video/intro.mp4")  # play once
player.play_playlist(["smb://nas/music/a.flac", "smb://nas/music/b.flac"], loop=True)
player.play_playlist("special://musicplaylists/mix.m3u")
player.stop()
```

These are independent commands. Each play call returns after Kodi accepts the
commands, stops current audio/video, and replaces the selected audio or video
queue. Use one media type per playlist. For extensionless URLs or ambiguous
formats, pass `media_type="audio"` or `media_type="video"`. Saved playlists
must be browsable by Kodi as directories. Looping repeats the whole selection.
Using `with MediaKodi(...) as player:` stops playback on exit, so keep the
context open for the intended playback duration.
