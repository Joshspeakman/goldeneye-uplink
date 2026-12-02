# Your own match server

Online rooms live on a match server. None is built into the launcher, and the launcher holds no account, key or
token: you name a server under **Match Server** (each one typed is saved). This folder is everything needed to run
your own: `ge7server.py` (Python 3, standard library only), the `Dockerfile` and `fly.toml` that put it on Fly.io,
and `edgegap.json`, the app version that puts it on Edgegap.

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

Edgegap starts a copy of the match server when someone asks for one, in the city nearest the players, on a port of
its own choosing; a copy stops itself after ten minutes with nobody connected (`EDGEGAP_IDLE_MINUTES` in
`edgegap.json`). `edgegap.json` is its app version: TCP 2360 named `gameport`, restart policy never. The
**game-servers** repository has the steps: the image built by GitHub Actions in your fork, the app version, and
starting and stopping a server (from Edgegap's dashboard, or with its tools). Edgegap gives each copy its own
address and port (`<id>.pr.edgegap.net:31504`): players type that under **Match Server**.

## Public rooms and passwords

A host's room is private (only its code lets people in) unless the **Online** tile's **Listing** says Public: then
**Find a Game** in every launcher using the same server lists it (with the same version of network play and the
same game file). **Room Name** is what the list shows, and a **Password** keeps a public or private room to those
who know it: the launcher keeps and sends only its hash (16 hex digits of SHA-256 of `room:` and the password), so
neither the server nor any file holds the password itself.

## On a computer of your own

`python3 ge7server.py --port 2360` runs it anywhere with Python 3. Players on the internet then need your
public address and TCP port 2360 forwarded to that computer; players on your own network can use its local
address. (For a game on your own network alone, Host a Game, Local Network, does this for you: your launcher
is the server.)

## Versions

A server only hosts games of its own network play protocol. The launcher's Check says when a server runs a
different version; both have to come from the same release.
