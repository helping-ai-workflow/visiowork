"""Rewrite the docked-stencil path in visio/windows.xml to the bare file name so the saved workspace resolves it next to the document (Q5 finding)."""
import re, sys, zipfile, shutil
p = sys.argv[1]; tmp = p + '.tmp'
zi = zipfile.ZipFile(p); zo = zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED)
for it in zi.infolist():
    d = zi.read(it.filename)
    if it.filename == 'visio/windows.xml':
        s = d.decode('utf-8'); s2 = re.sub(r"Document='[^']*\\([^'\\]*\.vssx)'", r"Document='\1'", s); assert s != s2; d = s2.encode('utf-8')
        print(re.findall(r"Document='[^']*'", s2))
    zo.writestr(it, d)
zo.close(); zi.close(); shutil.move(tmp, p)
