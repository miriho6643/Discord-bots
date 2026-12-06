# Discord Bot Collection

A collection of Discord bots for community management, status monitoring,
portal functions, music playback, gambling, and Minecraft server management.

## Setup

1. Install Python 3.10 or newer.
2. Install dependencies:

   ```bash
   python -m pip install -r requirements.txt
   ```

3. Copy `vars.py.example` to `vars.py` and fill in the values you use.
4. Start all bots:

   Windows:

   ```bat
   start_all.bat
   ```

   Linux or Git Bash:

   ```bash
   ./start_all.sh
   ```

## Security

Never commit Discord bot tokens, Twitch credentials, YouTube API keys, RCON
passwords, or `vars.py`. Rotate every credential that was previously
committed to version control.

## Configuration

Use [vars.py.example](vars.py.example) as the configuration template.
