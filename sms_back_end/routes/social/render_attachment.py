"""Bounded child process. Untrusted inputs never become downloadable originals."""
import io
import resource
import subprocess
import sys
from pathlib import Path

resource.setrlimit(resource.RLIMIT_CPU, (35, 36))
resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
resource.setrlimit(resource.RLIMIT_FSIZE, (24*1024**2, 24*1024**2))

if sys.argv[1]=="pdf":
    import pypdfium2 as pdf
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    doc = pdf.PdfDocument("input")
    if not 1<=len(doc)<=30:
        raise ValueError
    canvas=Canvas("output",pageCompression=1)
    for page in doc:
        w,h=page.get_size()
        if not 5<=min(w,h)<=max(w,h)<=6000:
            raise ValueError
        raster=page.render(scale=min(2,1500/max(w,h))).to_pil().convert("RGB")
        image=io.BytesIO()
        raster.save(image,format="JPEG",quality=85)
        image.seek(0)
        canvas.setPageSize((w,h))
        canvas.drawImage(ImageReader(image),0,0,w,h)
        canvas.showPage()
    canvas.save()
else:
    # Accept local MP4 or WebM only. Disable secondary network protocols.
    with open("input","rb") as src:
        header=src.read(12)
    container="mov" if header[4:8]==b"ftyp" else "matroska"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-threads","1",
        "-protocol_whitelist","file","-f",container,"-i","input","-map","0:v:0","-map","0:a:0?",
        "-map_metadata","-1","-map_chapters","-1","-filter_threads","1",
        "-vf","scale=960:540:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=24",
        "-c:v","libx264","-threads","1","-preset","veryfast","-pix_fmt","yuv420p",
        "-c:a","aac","-ac","2","-movflags","+faststart","-f","mp4","output"],check=True)
    if Path("output").stat().st_size<1000:
        raise ValueError
