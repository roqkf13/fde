# FEVEROUS (claims vs Wikipedia text + tables)
- URLs: https://huggingface.co/datasets/KingTechnician/feverous-label-evidence ; https://huggingface.co/datasets/Dzeniks/feverous_3way ; original https://github.com/Raldir/FEVEROUS (Apache-2.0 code) / https://fever.ai/dataset/feverous.html
- License: original FEVEROUS data CC BY-SA 3.0 (per fever.ai, not re-verified here); KingTechnician card has no license; Dzeniks card: mit
- Download date: 2026-11-26
- Files: kingtechnician_test.parquet (7,890 rows; label ClassLabel [SUPPORTS, REFUTES, NOT ENOUGH INFO]; challenge field), dzeniks_validation.parquet (7,775 rows; int label)
- Evidence is linearized text: table cells joined with "[ROW]" and " | ", sentences with "[SEP]".
