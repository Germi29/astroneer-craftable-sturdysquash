# Craftable Sturdysquash

A modern **Astroneer** mod (tested on **1.45.1.0**) that allows crafting **Sturdysquash Seeds** directly in your **Backpack Printer** for **1 Organic**.

Built as a clean, up-to-date replacement for older obsolete Sturdysquash crafting mods, using **AstroModIntegrator** + **UE4SS** so it works seamlessly on **both new and existing saves** (Base Game & Glitchwalkers) without conflicting with other printer mods.

---

## Features

- **Craftable in the Backpack Printer:** Adds `Sturdysquash Seed` (`Pumpkin_Seed_Offspring_01`) to the Backpack Printer.
- **Balanced Recipe:** Costs **1 Organic** per seed.
- **Works on Existing & New Saves:**
  - Automatically unlocked on new saves via `InitialUnlocks_Generous` & `GW_InitialUnlocks`.
  - Automatically unlocked for free (`0` Bytes) on existing saves when loading in via the included UE4SS Lua helper (`mod/Scripts/main.lua`).
- **Mod Compatible:** Uses `AstroModIntegrator` (`item_list_entries`) instead of overwriting `BackpackRail.uasset`, so it works alongside other mods that add recipes to the Backpack Printer.

## Requirements

- [Thunderstore-unreal_shimloader](https://thunderstore.io/c/astroneer/p/Thunderstore/unreal_shimloader/) (UE4SS)
- [atenfyr-AutoIntegrator](https://thunderstore.io/c/astroneer/p/atenfyr/AutoIntegrator/)

## Installation

Install directly using **r2modman**, **Thunderstore Mod Manager**, or **Gale**, then launch Astroneer with **Start modded**.

Once your save loads, wait 2–3 seconds and scroll through your **Backpack Printer** rows to find the **Sturdysquash Seed**.

---

## Building / Customizing from Source

If you want to customize the ingredient, count, or printer—or rebuild the `.pak` after a future Astroneer update—run [build_mod.py](build_mod.py) with Python 3 (stdlib only, no extra packages required):

```powershell
# Default: 1 Organic in Backpack Printer
py build_mod.py

# Example: 2 Organic in Backpack Printer
py build_mod.py --ingredient organic --count 2

# Example: Small Printer or both
py build_mod.py --printer small
py build_mod.py --printer both
```

---

## Español

Mod para **Astroneer** (probado en **1.45.1.0**) que permite fabricar la **Semilla de Sturdysquash** (*Semilla de robustabaza*) en la **Impresora de la Mochila** por **1 Orgánico**.

- Funciona tanto en **partidas nuevas** como en **partidas existentes** (juego base y *Glitchwalkers*).
- Compatible con otros mods de impresora gracias a `AstroModIntegrator` + `UE4SS`.
- Instalalo desde **r2modman** / **Thunderstore Mod Manager** (requiere `unreal_shimloader` y `AutoIntegrator`) e iniciá el juego con **Start modded**.

---

*Note: Parts of the build script, Lua helper, and icon were created with AI assistance and verified in-game on Astroneer 1.45.1.0.*
