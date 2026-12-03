# CS:GO cheating dataset (Kaggle emstatsl/csgo-cheating-dataset) — header sample

- https://www.kaggle.com/datasets/emstatsl/csgo-cheating-dataset (updated 2022-03-19; license "Unknown")
- Description: engagements of 10,000 clean players and 2,000 cheaters; arrays (players, 30 engagements, 192 ticks [5 s before, 1 s after], 5 vars: AttackerDeltaYaw, AttackerDeltaPitch, CrosshairToVictimYaw, CrosshairToVictimPitch, Firing).
- Full: cheaters/cheaters.npy 230,400,128 B; legit/legit.npy 1,152,000,128 B.
- Download date: 2026-11-26 (Kaggle download with the path slash encoded as %2F, HTTP Range first 1 MiB)
## Files
- `cheaters.npy.part_first1MB` — first 1 MiB of the zip-compressed cheaters.npy (raw deflate). Decoded npy header: `{'descr': '<f4', 'fortran_order': False, 'shape': (2000, 30, 192, 5)}`; ~805 engagements decodable. Parse only as data (do not np.load with allow_pickle).
