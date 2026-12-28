import os
from pathlib import Path
from gi.repository import GioUnix
import subprocess
run=Path(os.environ['RUN'])
assert Path.home()==run/'home'
viewer = run/'viewer.py'
viewer.write_text("from pathlib import Path\nimport sys,os\nPath(__file__).parent.joinpath('viewer-result').write_text(sys.argv[1])\n")
apps=Path(os.environ['XDG_DATA_HOME'])/'applications'
apps.mkdir(parents=True,exist_ok=True)
desk=apps/'test-matrix-viewer.desktop'
desk.write_text('[Desktop Entry]\nType=Application\nName=Test Viewer\nExec=/usr/bin/python3 "'+str(viewer)+'" %f\nMimeType=text/plain;\n')
subprocess.run(['update-desktop-database',str(apps)], check=True)
viewer_app=GioUnix.DesktopAppInfo.new_from_filename(str(desk))
assert viewer_app.set_as_default_for_type('text/plain')
