# Your own match server

Online rooms live on a match server. None is built into the launcher: you name one under **Match Server** (each
one typed is saved), or let the launcher get one from Edgegap (the **Online** tile). This folder is everything
needed to run your own: `ge7server.py` (Python 3, standard library only), the `Dockerfile` and `fly.toml` that
put it on Fly.io, and `edgegap.json` and `edgegap.py` that put it on Edgegap.

The server listens on **TCP port 2360** (one port carries the launchers' rooms and the games' matches). It stops
cleanly on SIGTERM: every open room is told the server is closing, then it exits.

Play is never peer to peer: every game in a room talks to this server, so put it near the players.

## On Fly.io

1. Install `flyctl` (fly.io/docs/flyctl/install) and sign in: `flyctl auth login`.
2. Copy this folder somewhere of your own and open a terminal in it.
3. In `fly.toml`, change `app = "your-app-name"` to a name of your own (it becomes `<name>.fly.dev`, and must be
   free on Fly), and `primary_region` to the region nearest your players (`flyctl platform regions`).
4. Create the app, without deploying yet: `flyctl launch --copy-config --no-deploy`
5. Deploy it, as exactly one machine (rooms and matches live in its memory): `flyctl deploy --ha=false`
6. Give it a dedicated IPv4 address (plain TCP needs one; Fly bills it monthly): `flyctl ips allocate-v4`

Then in the launcher: Host a Game or Join a Game, type `<name>.fly.dev` under **Match Server**, and press
**Check**: it should say the server is ready and show the round trip. Every player has to use the same server:
the invite a host copies reads `K7Q-M4X @ <name>.fly.dev`, and the Join field takes it whole.

To update it later (a new release of network play), deploy again from the new release's folder:
`flyctl deploy --ha=false`. Rooms open at that moment close.

## On Edgegap

Edgegap starts a copy of the match server when it is wanted, in the city nearest the players' public addresses,
and gives it a port of its own choosing (never 2360 outside). A copy stops itself after ten minutes with nobody
connected (`EDGEGAP_IDLE_MINUTES` in `edgegap.json`), and Edgegap stops any copy after 12 hours
(`max_duration`; its own limit is 24). Edgegap's free tier allows two apps and two versions: one app with one
version is all this needs.

**Once:** make an Edgegap account (app.edgegap.com), an API token (User Settings, Tokens), and note the container
registry's project, username and token (Container Registry). Then put the server's image in the registry and
register the app version that `edgegap.json` describes (app `goldeneye-uplink`, version `v1`, TCP 2360 named
`gameport`, 0.25 vCPU, 512 MB, restart policy *never*):

- **From GitHub:** in the repository's settings add the secrets `EDGEGAP_API_TOKEN`, `EDGEGAP_REGISTRY_USERNAME`,
  `EDGEGAP_REGISTRY_TOKEN` and the variable `EDGEGAP_REGISTRY_PROJECT`, then push a tag such as `server-v1`.
  The *Edgegap server* workflow builds the image, pushes it, and creates the version (or points it at the new
  image). Fly.io is untouched by it.
- **By hand**, with Docker, from this folder:

  ```
  docker build --platform linux/amd64 -t registry.edgegap.com/<project>/goldeneye-uplink-server:1 .
  docker push registry.edgegap.com/<project>/goldeneye-uplink-server:1
  EDGEGAP_API_TOKEN=... EDGEGAP_REGISTRY_PROJECT=<project> EDGEGAP_REGISTRY_USERNAME=... \
    EDGEGAP_REGISTRY_TOKEN=... python3 edgegap.py version --config edgegap.json --tag 1
  ```

  Use a new tag for every build: Edgegap caches images by tag.

**Starting one from a terminal** (in the repository, `./scripts/edgegap-deploy` does the same):

```
EDGEGAP_API_TOKEN=... python3 edgegap.py deploy --config edgegap.json [--ip <a player's public IP> ...]
```

With no `--ip` your own public address places it. It waits until the server is ready and prints its address
(`<id>.pr.edgegap.net:31504`) and the request id. Players type that address under **Match Server** with the
Online tile on **Edgegap**. Stop it with `python3 edgegap.py stop <request id>` (`./scripts/edgegap-stop`).

**From the launcher** (the Online tile, *Server From*):

- **Edgegap:** a server someone already started: type its address and port under Match Server.
- **Your Edgegap:** paste your API token; Host a Game, Online starts a server on your account near you, waits
  for it, and opens the room there. The invite carries its address. When you quit the launcher it offers to stop
  the server; the Online sheet's *Your Server* row stops it at any time.
- **Edgegap Lobby:** a lobby holds one Edgegap account for a group of friends. Everyone types the lobby's address
  and the passphrase the group chose; Host starts a server near the host (or uses the one running), Join finds
  it and the host's room with no code typed. The lobby is a small separate service (edgegap-kit's `lobby/`):
  it runs anywhere that is always on, Fly.io included.

The token and the passphrase are kept only in your own config folder (`GoldenEye Launcher/edgegap.json`, readable
by you alone), never in the game folder, a log or the game's settings, and no release ships one.

## On a computer of your own

`python3 ge7server.py --port 2360` runs it anywhere with Python 3. Players on the internet then need your
public address and TCP port 2360 forwarded to that computer; players on your own network can use its local
address. (For a game on your own network alone, Host a Game, Local Network, does this for you: your launcher
is the server.)

## Versions

A server only hosts games of its own network play protocol. The launcher's Check says when a server runs a
different version; both have to come from the same release.
