import os
import sys

# the scripts import each other as top-level modules; voice/dictation.py is stdlib-only, so it's tested here too
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "voice")]
