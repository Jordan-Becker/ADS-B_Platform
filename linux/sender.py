"""Use only the Beta 4 live decoder and the saved opt-in for this user."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'image'))
import contribute
if __name__=='__main__':
    contribute.CONFIG=Path(sys.argv[1])
    contribute.SOURCE=('127.0.0.1',int(sys.argv[2]))
    contribute.main()
