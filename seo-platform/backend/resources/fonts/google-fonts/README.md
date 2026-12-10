# Google Fonts for the Design Engine (SIL OFL 1.1)

The Design Engine's 16 font pairings use real Google Fonts families
(https://fonts.google.com — 1,961 open families, SIL OFL / Apache
licences, commercial use allowed, even in a product you sell):

- Shipped already: Inter, Libre Baskerville, Playfair Display, Poppins
  (TTF files in this folder's parent, `resources/fonts/`).
- NOT shipped yet — the 8 extra pairings need these: Roboto, Montserrat,
  Lato, Open Sans, Vollkorn, Ubuntu.

## Download

Run (from the repo root):

```bash
bash backend/resources/fonts/google-fonts/download.sh
```

The script downloads static TTFs from the `google/fonts` GitHub mirror
(https://github.com/google/fonts — the official upstream for these
families) into `backend/resources/fonts/google-fonts/`, and prints the
OFL licence note. Families served as variable fonts upstream
(Montserrat, Open Sans, Vollkorn) are downloaded as their variable
files and noted — Dompdf needs static weights, so prefer the static
files where the script finds them, and check the printed notes.

After downloading, register the families in
`backend/app/Support/DocumentOptions.php` (`FONT_FILES`) the same way
Inter / Poppins are registered today. Until then the renderer falls
back to the mapped shipped typography for those pairings (see
`DesignEngine::PAIRING_TYPOGRAPHY`); the pairing name is still
recorded in every design spec, and the sample PDFs use Helvetica
approximations.

## Licence

All families here are under the SIL Open Font License 1.1
(https://openfontlicense.org) — free to use, modify and distribute,
including commercially. Keep the `OFL.txt` that ships with each
family's download. basic-report (Typst Universe, MIT) uses Vollkorn +
Ubuntu — that is why those two families are in the list.
