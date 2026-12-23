"""Read-only desktop viewer for theHunter: Call of the Wild population saves."""
from __future__ import annotations

import os
import queue
import json
import struct
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
import zlib

try:
    FUR_TABLES = json.loads(Path(__file__).with_name("fur_tables.json").read_text(encoding="utf-8")).get("species", {})
except (OSError, ValueError):
    FUR_TABLES = {}
try:
    DIAMOND_THRESHOLDS = json.loads(Path(__file__).with_name("diamond_thresholds.json").read_text(encoding="utf-8")).get("thresholds", {})
except (OSError, ValueError):
    DIAMOND_THRESHOLDS = {}
DIAMOND_NAME_ALIASES = {
    "American Alligator": "Am. Alligator", "Antelope Jackrabbit": "Ant. Jackrabbit",
    "Cinnamon Teal": "Cin Teal", "Collared Peccary": "Coll. Peccary",
    "Eastern Cottontail Rabbit": "ECt Rabbit", "Eastern Grey Kangaroo": "EG Kangaroo",
    "Eastern Wild Turkey": "EW Turkey", "Eurasian Teal": "Eu.Teal",
    "Eurasian Wigeon": "Eu.Wigeon", "European Badger": "Euro Badger",
    "European Bison": "Euro Bison", "Harlequin Duck": "H Duck",
    "Rio Grande Turkey": "RG Turkey", "Rocky Mountain Elk": "RM Elk",
    "Saltwater Crocodile": "SW Crocodile", "Side-Striped Jackal": "S-Striped Jackal",
    "South American Tapir": "SA Tapir", "Tundra Bean Goose": "T.Bean Goose",
    "Western Capercaillie": "W.Capercaillie", "White-Nosed Coati": "WM Coati",
}


def fur_info(species: str, gender: int | None, seed: int | None, great_one=False):
    """Reconstruct fur variant from the save's visual variation seed."""
    blocks = FUR_TABLES.get(species, {})
    block = blocks.get(str(gender)) if gender in (1, 2) else None
    if not block or not isinstance(seed, int):
        return ("Great One", "great_one") if great_one else ("Unknown", "unknown")
    entries = block.get("entries", [])
    total = int(block.get("total", 0))
    if total <= 0 or not entries:
        return ("Great One", "great_one") if great_one else ("Unknown", "unknown")
    state = (seed * 0x343FD + 0x269EC3) & 0xFFFFFFFF
    roll = (((state >> 16) & 0x7FFF) * total) >> 15
    cumulative = 0
    chosen = entries[-1][0]
    for name, weight in entries:
        cumulative += int(weight)
        if roll < cumulative:
            chosen = name
            break
    probability = sum(int(w) for name, w in entries if name == chosen) / total
    rarity = ("super_rare" if probability < 0.0002 else "very_rare" if probability < 0.001
              else "rare" if probability < 0.01 else "uncommon" if probability < 0.05 else "common")
    if great_one or any(hint in chosen.casefold() for hint in ("fabled", "great one")):
        rarity = "great_one"
    return chosen, rarity


# The save format is a SAVE container around a zlib-compressed ADF document.
NATIVE = {
    0x0CA2821D: ("<B", 1), 0x580D0A62: ("<b", 1),
    0x86D152BD: ("<H", 2), 0xD13FCF93: ("<h", 2),
    0x075E4E4F: ("<I", 4), 0x192FE633: ("<i", 4),
    0xA139E01F: ("<Q", 8), 0x7515A207: ("<f", 4),
    0x34B4DBF8: (None, None),
}
TYPE_NAMES = {1: "Structure", 2: "Pointer", 3: "Array", 4: "InlineArray", 5: "Native", 7: "DefaultedNative"}

def read_save(path: Path) -> dict:
    raw = path.read_bytes()
    if len(raw) < 32 or raw[:4] != b"SAVE" or raw[16:20] != b"COMP":
        raise ValueError("This does not look like a supported COTW SAVE file.")
    payload = zlib.decompress(raw[32:])
    if len(payload) != struct.unpack_from("<I", raw, 8)[0]:
        raise ValueError("The save file is incomplete or corrupted.")
    data = payload[5:] if payload[5:9] == b" FDA" else payload
    if len(data) < 64 or data[:4] != b" FDA" or struct.unpack_from("<I", data, 4)[0] != 4:
        raise ValueError("Unsupported population file format (expected ADF version 4).")
    u32 = lambda off: struct.unpack_from("<I", data, off)[0]
    inst_off, def_count, def_off = u32(12), u32(16), u32(20)
    name_count, names_off, total = u32(32), u32(36), u32(40)
    if total != len(data):
        raise ValueError("ADF document length does not match its header.")
    lengths = data[names_off:names_off + name_count]
    pos = names_off + name_count
    names = []
    for length in lengths:
        names.append(data[pos:pos + length].decode("latin-1")); pos += length + 1
    def name(i): return names[i] if 0 < i < len(names) else ""
    defs, cursor = {}, def_off
    for _ in range(def_count):
        dtype, size, _u, th, ni, _r, _flags, elem, inline_n, count = struct.unpack_from("<10I", data, cursor)
        cursor += 40
        fields = []
        if dtype == 1:
            for _ in range(count):
                n, _r, fth, fsize, offset, _r2, _default, _r3 = struct.unpack_from("<8I", data, cursor)
                cursor += 32
                fields.append((name(n), fth, offset & 0xffffff))
        defs[th] = (dtype, size, name(ni), elem, inline_n, fields)
    n_instances = (def_off - inst_off) // 24
    if n_instances < 1: raise ValueError("ADF document has no root instance.")
    _nh, root_hash, root_off, _root_size, _p1, _p2 = struct.unpack_from("<6I", data, inst_off)
    def parse_struct(th, off, depth=0):
        if depth > 32: raise ValueError("ADF structure nesting is too deep.")
        dtype, _size, label, elem, inline_n, fields = defs[th]
        result = {}
        for key, fth, field_off in fields:
            here = off + field_off
            if fth in NATIVE:
                fmt, width = NATIVE[fth]
                if fmt is None:
                    rel, length = struct.unpack_from("<2I", data, here)
                    result[key] = data[rel:rel+length].decode("latin-1", "replace")
                else: result[key] = struct.unpack_from(fmt, data, here)[0]
                continue
            ft, fsize, _fn, felem, finline, _ff = defs[fth]
            if ft == 1: result[key] = parse_struct(fth, here, depth + 1)
            elif ft in (2, 3):
                rel, _cap, count, _reserved = struct.unpack_from("<4I", data, here)
                if not count: result[key] = []
                elif felem in NATIVE:
                    fmt, width = NATIVE[felem]
                    if fmt is None: raise ValueError("Unsupported string array in save.")
                    result[key] = list(struct.unpack_from("<" + str(count) + fmt[1:], data, root_off + rel))
                else:
                    et, stride, *_ = defs[felem]
                    if stride <= 0 or count > 100000: raise ValueError("Invalid ADF array size.")
                    result[key] = [parse_struct(felem, root_off + rel + i*stride, depth + 1) for i in range(count)] if et == 1 else []
            elif ft == 4:
                if felem in NATIVE:
                    fmt, _w = NATIVE[felem]
                    result[key] = list(struct.unpack_from("<" + str(finline) + fmt[1:], data, here))
                else:
                    et, stride, *_ = defs[felem]
                    result[key] = [parse_struct(felem, here+i*stride, depth+1) for i in range(finline)] if et == 1 else []
        return result
    return parse_struct(root_hash, root_off)


RESERVES = {
    0: "Hirschfelden", 1: "Layton Lake District", 2: "Medved-Taiga", 3: "Vurhonga Savanna",
    4: "Parque Fernando", 6: "Yukon Valley", 8: "Cuatro Colinas", 9: "Silver Ridge Peaks",
    10: "Te Awaroa", 11: "Rancho del Arroyo", 12: "Mississippi Acres Preserve", 13: "Revontuli Coast",
    14: "New England Mountains", 16: "Emerald Coast", 17: "Sundarpatan", 18: "Salzwiesen Park",
    19: "Askiy Ridge",
}

SPECIES = {}
for _pair in """
1A5D1561 Euro Rabbit;C5FA6C5D Canada Goose;7D804490 Red Fox;8527AFD1 Red Fox;7A5DC096 Roe Deer;9BAE9443 Roe Deer;2F9AC7B7 Fallow Deer;08CBEB4A Wild Boar;5DA156C9 Wild Boar;D8B6A893 Red Deer;1998199C Red Deer;3EFC8F2B European Bison;7193A92E Mallard;49241CFB Jackrabbit;B54E5E8B Coyote;D78E5F19 Blacktail Deer;E53D3987 Whitetail Deer;9119DA8D Black Bear;94979CF9 Roosevelt Elk;0941ABE8 Moose;6C0365E2 Moose;04705D5B Musk Deer;6A0D3A58 Reindeer;6C1FAF80 Eurasian Lynx;72A82AAB Brown Bear;74E5BC8E Scrub Hare;2FDCAF40 Side-Striped Jackal;F243B31E Springbok;7489DC93 Lesser Kudu;B79E88B2 Warthog;0AF54EC2 Blue Wildebeest;4471AF29 Gemsbok;82770585 Lion;C55BB24F Cape Buffalo;68B2DEB2 Cinnamon Teal;671D4603 Blackbuck;CB0DA701 Axis Deer;2DD9214B Puma;B0113E10 Mule Deer;2C52E985 Water Buffalo;4AE050AB Harlequin Duck;D15DFA04 Grey Wolf;A58D7467 Caribou;D0B0397E Grizzly Bear;D9CA14CA Plains Bison;8800170D European Hare;3D39E423 Iberian Mouflon;B24527CB Ronda Ibex;6E5A275A Beceite Ibex;F9D247A6 Gredos Ibex;01C2CAB9 SES Ibex;117DE092 Iberian Wolf;2D30B3CE Pronghorn;42832763 Mountain Goat;4AEF8190 Desert Bighorn Sheep;B99FE58F Rocky Mountain Elk;81E18062 Turkey;BA6F80F5 Sika Deer;39A2566C Chamois;2D774864 Feral Pig;C1784891 Feral Goat;C5D0C033 Pheasant;74CDE657 Antelope Jackrabbit;6B20CB0D Collared Peccary;16272898 Rio Grande Turkey;C500A572 Collared Peccary;0AB96B2A Mexican Bobcat;6B7BBB47 Eastern Wild Turkey;47FBE619 Eastern Cottontail Rabbit;641A2A22 Bobwhite Quail;3C761CE6 Raccoon;7E2215FB Gray Fox;BAF2D3A2 American Alligator;02B03AA7 Mallard;03130989 Rock Ptarmigan;0520122F Eurasian Wigeon;0F0E0C0D Goldeneye;1FC06069 Mountain Hare;3C8F0FDF Tufted Duck;4D6A0968 Black Grouse;52EF84DD Tundra Bean Goose;68A8F118 Willow Ptarmigan;6CF26075 Hazel Grouse;8B196622 Eurasian Teal;93119A6A Western Capercaillie;CD28471F Greylag Goose;F26ED19D Raccoon Dog;98898BC6 Bobcat;CCA8FDF2 Green-Winged Teal;739A4F18 Eastern Grey Kangaroo;BA302E00 Saltwater Crocodile;A46DF63D Banteng;D0BAD3B3 Javan Rusa;0068A2CA Hog Deer;5A6BDC6E Magpie Goose;8FF3825F Sambar;C7863902 Stubble Quail;08D561A7 Fallow Deer;1BA02D21 Blue Sheep;667FD673 Snow Leopard;6AFEE60D Nilgai;70B57F22 Tibetan Fox;7DB513D7 Wild Yak;A422C7F7 Barasingha;A6600B19 Woolly Hare;BFA52415 Bengal Tiger;FB4C7AD6 Tahr;85AB7ECC Muntjac;B4FA5ACB Gadwall;DC04B632 Ferruginous Duck;076BD575 Manitoban Elk;258D2BF1 Caribou;2E23A6BB Wood Bison;30B0FF0D Wood Duck;359ED173 Pintail;BD743BAE Snow Goose;E083E2A0 Dusky Grouse;E86A46B0 Beaver;07309B0D Woodcock;9DCD15DA European Badger;833A5EC5 Red Fox;8C64B1C1 Pine Marten;9B24AD93 American Mink;F15B4F5E Red Grouse;7EB7EDF9 ???;1EF56EFA Taruca;26285883 White-Nosed Coati;4F3179A5 Ocelot;9867B3EA Vicuña;9D77C6A9 Spectacled Bear;ADF85A22 Jaguar;B0D19036 South American Tapir;D5BE8FC1 Black Caiman;ED22CA6D Capybara;F156BC8F Greater Grison
""".split(";"):
    _code, _species = _pair.strip().split(" ", 1)
    SPECIES[int(_code, 16)] = _species


class Viewer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("COTW Population Viewer")
        self.geometry("1240x820")
        self.minsize(980, 640)
        self.configure(bg="#111a17")
        self.files: dict[str, Path] = {}
        self.animals: list[dict] = []
        self.results = queue.Queue()
        self._style()
        self._build()
        self.status.configure(text="Looking for COTW population files…")
        self.update_idletasks()
        self.after(100, self._poll_results)
        self.find_saves()
        self.after(100, self._bring_to_front)

    def _bring_to_front(self):
        self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()
        self.after(900, lambda: self.attributes("-topmost", False))

    def _style(self):
        s = ttk.Style(self); s.theme_use("clam")
        s.configure("TFrame", background="#17191d")
        s.configure("TLabel", background="#17191d", foreground="#f1f0ed", font=("Segoe UI", 11))
        s.configure("Title.TLabel", font=("Segoe UI Semibold", 23), foreground="#f5f2ec")
        s.configure("Muted.TLabel", foreground="#a6adb7", font=("Segoe UI", 10))
        s.configure("TButton", background="#343b47", foreground="#ffffff", borderwidth=0, padding=(15, 9), font=("Segoe UI Semibold", 10))
        s.map("TButton", background=[("active", "#465161")])
        s.configure("TCombobox", fieldbackground="#24272d", background="#343b47", foreground="#f1f0ed", arrowcolor="#d4b77a", padding=5)
        s.configure("TEntry", fieldbackground="#24272d", foreground="#f1f0ed", insertcolor="#f1f0ed")
        s.configure("Treeview", background="#202329", fieldbackground="#202329", foreground="#e7e7e5", rowheight=35, borderwidth=0, font=("Segoe UI", 10))
        s.configure("Treeview.Heading", background="#30343d", foreground="#ffffff", relief="flat", font=("Segoe UI Semibold", 10), padding=10)
        s.map("Treeview", background=[("selected", "#414b5a")])

    def _build(self):
        top = ttk.Frame(self, padding=(24, 22, 24, 12)); top.pack(fill="x")
        ttk.Label(top, text="POPULATION VIEWER", style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="Choose save folder…", command=self.choose_folder).pack(side="right")
        sub = ttk.Frame(self, padding=(24, 0, 24, 16)); sub.pack(fill="x")
        ttk.Label(sub, text="TheHunter: Call of the Wild", style="Muted.TLabel").pack(side="left")
        self.status = ttk.Label(sub, text="Looking for population files…", style="Muted.TLabel"); self.status.pack(side="right")
        bar = ttk.Frame(self, padding=(24, 12)); bar.pack(fill="x")
        ttk.Label(bar, text="RESERVE", style="Muted.TLabel").pack(side="left", padx=(0, 9))
        self.reserve = ttk.Combobox(bar, state="readonly", width=33); self.reserve.pack(side="left")
        self.reserve.bind("<<ComboboxSelected>>", self.load_selected)
        self.search = tk.StringVar(); self.search.trace_add("write", lambda *_: self.populate_table())
        ttk.Label(bar, text="SEARCH", style="Muted.TLabel").pack(side="left", padx=(28, 9))
        e = ttk.Entry(bar, textvariable=self.search, width=32); e.pack(side="left", ipady=4)
        self.total = ttk.Label(bar, text="", style="Muted.TLabel"); self.total.pack(side="right")
        cards = ttk.Frame(self, padding=(24, 0, 24, 12)); cards.pack(fill="x")
        self.card_labels = []
        for title in ("ANIMALS", "SPECIES", "MALES", "FEMALES", "RARE FURS", "DIAMONDS"):
            card = tk.Frame(cards, bg="#24272d", padx=15, pady=13, highlightbackground="#3a3f49", highlightthickness=1)
            card.pack(side="left", fill="x", expand=True, padx=(0, 9))
            tk.Label(card, text=title, bg="#24272d", fg="#aeb5bf", font=("Segoe UI Semibold", 9)).pack(anchor="w")
            val = tk.Label(card, text="—", bg="#24272d", fg="#f5f2ec", font=("Segoe UI Semibold", 22)); val.pack(anchor="w", pady=(4, 0))
            self.card_labels.append(val)
        pane = ttk.Panedwindow(self, orient="horizontal"); pane.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        left = ttk.Frame(pane); right = ttk.Frame(pane); pane.add(left, weight=1); pane.add(right, weight=3)
        ttk.Label(left, text="SPECIES", style="Muted.TLabel").pack(anchor="w", pady=(4, 7))
        self.species_tree = ttk.Treeview(left, columns=("count",), show="tree headings", height=20)
        self.species_tree.heading("#0", text="Animal"); self.species_tree.heading("count", text="Count")
        self.species_tree.column("#0", width=185); self.species_tree.column("count", width=70, anchor="e")
        self.species_tree.pack(fill="both", expand=True)
        self.species_tree.bind("<<TreeviewSelect>>", self.species_filter)
        ttk.Label(right, text="ANIMAL POPULATION", style="Muted.TLabel").pack(anchor="w", pady=(4, 7))
        cols = ("marks", "species", "gender", "fur", "weight", "score", "group")
        self.table = ttk.Treeview(right, columns=cols, show="headings")
        for c, label, width in zip(cols, ("Marks", "Species", "Gender", "Fur type", "Weight", "Trophy score", "Group"), (150, 190, 90, 150, 100, 120, 70)):
            self.table.heading(c, text=label); self.table.column(c, width=width, anchor="w" if c == "species" else "center")
        scroll = ttk.Scrollbar(right, command=self.table.yview); self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True); scroll.pack(side="right", fill="y")
        self.table.tag_configure("rare", foreground="#f0c46a")
        self.table.tag_configure("diamond", foreground="#83c9e8")
        self.table.tag_configure("great", foreground="#d6a3e8")
        foot = ttk.Frame(self, padding=(24, 0, 24, 12)); foot.pack(fill="x")
        ttk.Label(foot, text="♦ Predicted diamond   ·   ✦ Rare fur   ·   ★ Great One   ·   Fur is reconstructed from the save seed   ·   Read only", style="Muted.TLabel").pack(anchor="w")
        ttk.Label(foot, text="Made by RvsSonder", style="Muted.TLabel").pack(anchor="e", pady=(4, 0))

    def choose_folder(self):
        start = str(next(iter(self.files.values())).parent) if self.files else str(Path.home())
        chosen = filedialog.askdirectory(initialdir=start, title="Choose the folder containing animal_population files")
        if chosen: self.find_saves(Path(chosen))

    def find_saves(self, chosen: Path | None = None):
        self.status.configure(text="Looking for COTW population files…")
        threading.Thread(target=self._discover_saves, args=(chosen,), daemon=True).start()

    def _discover_saves(self, chosen: Path | None = None):
        candidates = [chosen] if chosen else []
        home = Path.home()
        docs = [home / "Documents", Path(os.environ.get("OneDrive", home / "OneDrive")) / "Documents"]
        for d in docs: candidates.extend([d / "Avalanche Studios" / "COTW" / "Saves"])
        # Windows may redirect Documents to OneDrive; include that common location.
        candidates.append(home / "OneDrive" / "Documents" / "Avalanche Studios" / "COTW" / "Saves")
        folders = []
        for base in candidates:
            if base and base.is_dir():
                folders.extend([base] if list(base.glob("animal_population_*")) else [p for p in base.iterdir() if p.is_dir() and list(p.glob("animal_population_*"))])
        folders = list(dict.fromkeys(folders))
        reserve_files = {}
        populated_candidates = []
        for folder in folders:
            profile_files = sorted(folder.glob("animal_population_*"))
            if not profile_files:
                continue
            for path in profile_files:
                idx = path.name.rsplit("_", 1)[-1]
                if not idx.isdigit():
                    continue
                mtime = path.stat().st_mtime
                has_animals = False
                try:
                    root = read_save(path)
                    count = sum(len(group.get("Animals", []) or []) for pop in (root.get("Populations", []) or []) for group in (pop.get("Groups", []) or []))
                    if count:
                        has_animals = True
                except Exception:
                    pass
                # Keep the newest populated copy of each reserve across every
                # profile; fall back to the newest copy when none is populated.
                reserve_files.setdefault(idx, []).append((mtime, path, has_animals))
                if has_animals:
                    populated_candidates.append((mtime, idx))
        if not reserve_files:
            self.results.put(("none", None)); return
        selected = {}
        for idx, versions in reserve_files.items():
            populated = [item for item in versions if item[2]]
            selected[idx] = max(populated or versions, key=lambda item: item[0])[1]
        default_idx = max(populated_candidates)[1] if populated_candidates else max(
            ((path.stat().st_mtime, idx) for idx, path in selected.items())
        )[1]
        self.results.put(("files", (selected, default_idx)))

    def load_selected(self, _event=None):
        label = self.reserve.get()
        if not label: return
        idx = label.rsplit("#", 1)[-1].rstrip(")")
        path = self.files.get(idx)
        if not path: return
        self.status.configure(text=f"Loading {path.name}…")
        threading.Thread(target=self._read_population, args=(idx, path), daemon=True).start()

    def _read_population(self, idx, path):
        try:
            root = read_save(path)
            animals = []
            for population in root.get("Populations", []) or []:
                species_hash = population.get("NameHashId", 0)
                species = SPECIES.get(species_hash, f"Unknown species ({species_hash:08X})")
                for gi, group in enumerate(population.get("Groups", []) or []):
                    for animal in group.get("Animals", []) or []:
                        gender = animal.get("Gender")
                        great_one = bool(animal.get("IsGreatOne", 0))
                        fur, rarity = fur_info(species, gender, animal.get("VisualVariationSeed"), great_one)
                        animals.append({"species": species, "gender": gender, "weight": animal.get("Weight"), "score": animal.get("Score"), "group": gi, "fur": fur, "rarity": rarity, "great_one": great_one})
            self.results.put(("loaded", (idx, path, animals)))
        except Exception as exc:
            self.results.put(("error", (path, str(exc))))

    def _poll_results(self):
        try:
            while True:
                kind, value = self.results.get_nowait()
                if kind == "none":
                    self.status.configure(text="No population files found — choose the save folder")
                elif kind == "files":
                    self.files, default_idx = value
                    labels = [f"{RESERVES.get(int(i), 'Reserve ' + i)}  (#{i})" for i in sorted(self.files, key=int)]
                    self.reserve.configure(values=labels)
                    if labels:
                        indices = sorted(self.files, key=int)
                        self.reserve.current(indices.index(default_idx) if default_idx in indices else 0)
                        self.load_selected()
                elif kind == "loaded":
                    _idx, path, self.animals = value
                    self._mark_diamonds()
                    self.status.configure(text=(f"No population data in {path.name}" if not self.animals else f"Loaded {path.name} · read only"))
                    self.species_filter(None, reset=True)
                elif kind == "error":
                    path, error = value
                    self.animals = []
                    self.status.configure(text=f"Could not read {path.name}")
                    messagebox.showerror("Could not read population file", error, parent=self)
        except queue.Empty:
            pass
        self.after(100, self._poll_results)

    def species_filter(self, _event=None, reset=False):
        if not reset:
            selection = self.species_tree.selection()
            selected = selection[0] if selection else "__all__"
            self.filter_species = None if selected == "__all__" else selected
            self.populate_table()
            return
        # Rebuild species table and restore no filter when reserve changes.
        selected = "__all__"
        self.filter_species = None
        self.species_tree.delete(*self.species_tree.get_children())
        counts = {}
        for a in self.animals: counts[a["species"]] = counts.get(a["species"], 0) + 1
        self.species_tree.insert("", "end", iid="__all__", text="All species", values=(len(self.animals),))
        for species, count in sorted(counts.items()): self.species_tree.insert("", "end", iid=species, text=species, values=(count,))
        self.species_tree.selection_set(selected if selected in self.species_tree.get_children() else "__all__")
        self.card_labels[0].configure(text=f"{len(self.animals):,}")
        self.card_labels[1].configure(text=str(len(counts)))
        self.card_labels[2].configure(text=str(sum(a["gender"] == 1 for a in self.animals)))
        self.card_labels[3].configure(text=str(sum(a["gender"] == 2 for a in self.animals)))
        self.card_labels[4].configure(text=str(sum(a["rarity"] in {"rare", "very_rare", "super_rare", "great_one"} for a in self.animals)))
        self.card_labels[5].configure(text=str(sum(a.get("predicted_diamond", False) for a in self.animals)))
        self.populate_table()

    def _mark_diamonds(self):
        for animal in self.animals:
            score = animal.get("score")
            species = animal["species"]
            threshold = DIAMOND_THRESHOLDS.get(species) or DIAMOND_THRESHOLDS.get(DIAMOND_NAME_ALIASES.get(species, ""))
            animal["predicted_diamond"] = bool(isinstance(score, (int, float)) and threshold is not None and score >= threshold)

    def populate_table(self):
        if not hasattr(self, "table"): return
        self._table_generation = getattr(self, "_table_generation", 0) + 1
        generation = self._table_generation
        self.table.delete(*self.table.get_children())
        query = self.search.get().casefold()
        rows = [a for a in self.animals if (not getattr(self, "filter_species", None) or a["species"] == self.filter_species) and query in a["species"].casefold()]
        rows.sort(key=lambda a: (a["species"], -(a["score"] or 0), -(a["weight"] or 0)))
        self._table_rows = rows[:600]
        shown = len(self._table_rows)
        suffix = " · search to narrow" if len(rows) > shown else ""
        self.total.configure(text=f"Showing {shown:,} of {len(rows):,} animals{suffix}")
        self._insert_table_chunk(generation, 0)

    def _insert_table_chunk(self, generation, start):
        if generation != self._table_generation:
            return
        end = min(start + 40, len(self._table_rows))
        for a in self._table_rows[start:end]:
            gender = {1: "Male", 2: "Female"}.get(a["gender"], "Unknown")
            marks = "  ".join(mark for mark, active in (("★ GREAT ONE", a["great_one"]), ("♦ DIAMOND", a.get("predicted_diamond")), ("✦ RARE", a["rarity"] in {"rare", "very_rare", "super_rare"})) if active)
            tag = "great" if a["great_one"] else "diamond" if a.get("predicted_diamond") else "rare" if a["rarity"] in {"rare", "very_rare", "super_rare"} else ""
            self.table.insert("", "end", values=(marks, a["species"], gender, a["fur"], f"{a['weight']:g}" if a["weight"] is not None else "—", f"{a['score']:g}" if a["score"] is not None else "—", a["group"] + 1), tags=(tag,) if tag else ())
        if end < len(self._table_rows):
            self.after(1, self._insert_table_chunk, generation, end)


if __name__ == "__main__":
    try:
        Viewer().mainloop()
    except Exception as exc:
        import traceback
        from tkinter import messagebox
        log = Path(__file__).with_name("viewer_error.log")
        log.write_text(traceback.format_exc(), encoding="utf-8")
        messagebox.showerror("COTW Population Viewer", f"The viewer could not start. Details were saved to {log}.")
