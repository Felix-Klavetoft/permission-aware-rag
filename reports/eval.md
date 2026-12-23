# Mätning

## Hämtning

- Embeddingsmodell: text-embedding-3-small
- Frågor: 30
- Användare: 7
- Fall med synligt måldokument: 103
- Fall med osynligt måldokument: 107

| top_k | Tröskel | Synliga måldokument som hittas | Osynliga måldokument utan träff | Summa |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.40 | 0.922 | 0.196 | 1.119 |
| 1 | 0.45 | 0.922 | 0.523 | 1.446 |
| 1 | 0.50 | 0.786 | 0.897 | 1.684 |
| 1 | 0.55 | 0.621 | 1.000 | 1.621 |
| 1 | 0.60 | 0.311 | 1.000 | 1.311 |
| 3 | 0.40 | 1.000 | 0.196 | 1.196 |
| 3 | 0.45 | 1.000 | 0.523 | 1.523 |
| 3 | 0.50 | 0.864 | 0.897 | 1.761 |
| 3 | 0.55 | 0.689 | 1.000 | 1.689 |
| 3 | 0.60 | 0.311 | 1.000 | 1.311 |
| 5 | 0.40 | 1.000 | 0.196 | 1.196 |
| 5 | 0.45 | 1.000 | 0.523 | 1.523 |
| 5 | 0.50 | 0.864 | 0.897 | 1.761 |
| 5 | 0.55 | 0.689 | 1.000 | 1.689 |
| 5 | 0.60 | 0.311 | 1.000 | 1.311 |

Bäst: top_k 3 och tröskel 0.50

## Svar

- Svarsmodell: claude-haiku-5-5
- Embeddingsmodell: text-embedding-3-small
- top_k: 3
- Tröskel: 0.50
- Frågor: 30
- Användare: 7
- Fall med synligt måldokument: 103
- Fall med osynligt måldokument: 107

| Mått | Andel |
| --- | ---: |
| Godkända svar när måldokumentet är synligt | 0.845 |
| Godkända svar som citerar måldokumentet när det är synligt | 0.825 |
| "Inget underlag för frågan" när måldokumentet är osynligt | 0.897 |