F = {'S': ['01111','10000','10000','01110','00001','00001','11110'], 'Q': ['01110','10001','10001','10001','10101','10010','01101'],
     '6': ['00110','01000','10000','11110','10001','10001','01110'], 'E': ['11111','10000','10000','11110','10000','10000','11111'],
     'M': ['10001','11011','10101','10101','10001','10001','10001'], ' ': ['00000']*7}
def rows(text, scale=2, base=1):
    """per time step: list of PRI positions lit; glyph row r (top) -> high frequency"""
    out = []
    for ch in text:
        g = F[ch]
        for col in range(5):
            lit = [r for r in range(7) if g[r][col] == '1']
            pos = sorted(base + (6 - r) * scale + k for r in lit for k in range(scale))
            out.append(pos)
        out.append([])
    return out
