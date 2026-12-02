# Vercel entry point: Vercel runs the `handler` class for every request.
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import Hook


class handler(Hook):
    pass
