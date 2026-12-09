---
title: GoldenEye Uplink
description: >-
  GoldenEye 007 (Nintendo 64, 1997) online: deathmatch for two to four and
  the story campaign in co-op for up to four, across Windows, macOS and Linux.
date: '2026-12-09'
modified_time: '2026-12-09'
locale: en_US
flat_title: true
---

_GoldenEye 007_ (Rare, 1997, Nintendo 64) played together over the internet:
deathmatch for two to four players and the whole story campaign in co-op for up
to four, each player on their own PC or Mac with the whole screen. It runs the
game's own code, compiled natively from the
[GoldenEye 007 decompilation](https://github.com/n64decomp/007), with its own
launcher, match server and installers. You bring your own ROM.

[What it adds](#what-it-adds) · [Download](#download) · [See it running](#see-it-running) · [Documentation](#documentation)

## What it adds

<div class="cblock" markdown="1">

- **Online deathmatch:** rooms with a code, an invite that names the server, no
  ports to open. Windows, macOS and Linux play in the same room and compute the
  identical match.
- **The campaign in co-op:** up to four Bonds in the solo missions, shared
  objectives, rejoining beside a partner, Bond's watch as a shared pause, and
  missions that chain from Dam to Egyptian.
- **Local network play:** the host's launcher is the server.
- **A launcher** for every system: settings, saved match servers, the game's own
  character photos from your ROM, full controller use.
- **Installers:** a one-file Windows setup that checks your ROM, a macOS app
  folder, a Linux folder.
- **Public rooms** under Find a Game, with names and optional passwords.
- **Keys and Buttons** in the launcher for every key, mouse button and
  controller button, **updates** from the launcher, the game's **watch music**,
  and a **crash log** you choose to send.
- **Fixes** for a crash above 60 fps, a start-up stall and a level-load hang.

</div>

The [README](https://github.com/Joshspeakman/goldeneye-uplink#readme) has the
full list.

## Download

<div class="cblock" markdown="1">

| System | Download | Needs |
|---|---|---|
| **Windows** | [Setup.exe](https://github.com/Joshspeakman/goldeneye-uplink/releases/latest) | Windows 10 or 11, 64-bit |
| **macOS** | [macOS tarball](https://github.com/Joshspeakman/goldeneye-uplink/releases/latest) | Apple silicon, macOS 13 or newer |
| **Linux** | [Linux tarball](https://github.com/Joshspeakman/goldeneye-uplink/releases/latest) | 64-bit x86 |

**Bring your own ROM:** the US version (`.z64`). The downloads contain no ROM
and no game assets; the game prepares them from your file on your machine.
Every player in a room needs the same release.

</div>

## See it running

<div class="viewer" id="viewer">
  <div class="vbar">
    <span class="dots"><i></i><i></i><i></i></span>
    <span class="lbl">viewer &mdash; in-engine captures, 3840&times;2160</span>
    <span class="idx" id="vIdx">1 / 14</span>
  </div>
  <div class="vstage">
    <img id="vImg" src="img/shots/feature-splitscreen.jpg" alt="GoldenEye 007 — 2-player split-screen, in-engine capture">
    <button class="vbtn prev" id="vPrev" aria-label="previous capture">&#8249;</button>
    <button class="vbtn next" id="vNext" aria-label="next capture">&#8250;</button>
  </div>
  <div class="vcap"><span id="vCap">2-player split-screen &mdash; v0.5.0</span></div>
</div>

## Documentation

- [Network play](netplay.md): hosting, joining, co-op missions, how matches stay in step.
- [Running a match server](https://github.com/Joshspeakman/goldeneye-uplink/blob/main/tools_pc/netplay/SERVER.md): Fly.io, Edgegap or any computer.
- [Documentation](documentation.md): the port layer, the N64-to-PC bug catalogue, building.

Uplink is built on the
[GoldenEye 007 PC port](https://github.com/jkdansereau/goldeneye-pc-port)
(v0.6.0), which made a native GoldenEye possible; its engineering record is
[Porting notes](porting-notes.md).

<script>
  // console-viewer carousel: one media slot, cycle the captures. Vanilla JS.
  (function () {
    var slides = [
      { src:"img/shots/feature-splitscreen.jpg", cap:"2-player split-screen — v0.5.0" },
      { src:"img/shots/feature-options.jpg", cap:"PC options menu, custom crosshair colour — v0.5.0" },
      { src:"img/shots/shot-01.jpg", cap:"Dam — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-03.jpg", cap:"Runway — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-04.jpg", cap:"Surface — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-09.jpg", cap:"Frigate — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-11.jpg", cap:"Surface 2 — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-16.jpg", cap:"Statue — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-20.jpg", cap:"Archives — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-21.jpg", cap:"Cradle — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-24.jpg", cap:"Aztec — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-27.jpg", cap:"Control — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-28.jpg", cap:"Streets — v0.5.0 intro attract, 4K" },
      { src:"img/shots/shot-29.jpg", cap:"Jungle — v0.5.0 intro attract, 4K" }
    ];
    var img = document.getElementById("vImg"),
        cap = document.getElementById("vCap"),
        idx = document.getElementById("vIdx"),
        i = 0;
    function show(n) {
      i = (n + slides.length) % slides.length;
      img.src = slides[i].src;
      img.alt = "GoldenEye 007 — " + slides[i].cap +
                ", in-engine capture, 3840×2160";
      cap.textContent = slides[i].cap;
      idx.textContent = (i + 1) + " / " + slides.length;
    }
    document.getElementById("vPrev").addEventListener("click", function () { show(i - 1); });
    document.getElementById("vNext").addEventListener("click", function () { show(i + 1); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "ArrowLeft") show(i - 1);
      else if (e.key === "ArrowRight") show(i + 1);
    });
    show(0);
  })();
</script>

<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  "name": "GoldenEye Uplink",
  "applicationCategory": "GameApplication",
  "description": "GoldenEye 007 (Rare, 1997, Nintendo 64) online: deathmatch and a co-op campaign across Windows, macOS and Linux, compiled natively from the GoldenEye 007 decompilation. Ships no ROM and no game assets; you supply your own.",
  "operatingSystem": ["Windows", "macOS", "Linux"],
  "downloadUrl": "https://github.com/Joshspeakman/goldeneye-uplink/releases/latest",
  "license": "https://opensource.org/licenses/MIT",
  "isAccessibleForFree": true,
  "url": "https://joshspeakman.github.io/goldeneye-uplink/",
  "sameAs": "https://github.com/Joshspeakman/goldeneye-uplink"
}
</script>
