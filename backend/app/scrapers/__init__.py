from .spitogatos import SpitogatosScraper
from .xe import XeScraper

SCRAPERS = {"xe": XeScraper, "spitogatos": SpitogatosScraper}

__all__ = ["SCRAPERS", "SpitogatosScraper", "XeScraper"]
