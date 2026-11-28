"""Every field of a CRM listing the bulk editor can show, export and change.

Four kinds of keys:

* ``f:<Key>``: a field of the CRM's edit form (``AdminSvc::UpdateListing``), e.g. ``f:CurrentPrice``. It is read
  from ``ListingDetailsFull`` under ``update.read_key(Key)``; the editable ones can be changed in bulk.
* ``d:<Key>``: a value the CRM keeps by itself (``ListingDetailsFull`` / the grid only), read-only.
* ``t:<ID>``: an attribute tag (Χαρακτηριστικά), e.g. ``t:6`` = Υ/Δ. Its TypeID follows the panel's own save
  (``switch(b.TagName)`` in admin-built.js): whole numbers 1, decimals 5, fixed-list texts 2, yes/no 4.
* ``e:<Key>``: the owner link (Στοιχεία Ανάθεσης, ``EntrustCust``): ``e:Comments`` (Παρατηρήσεις),
  ``e:Instructions`` (Οδηγίες).

Plain keys (``code``, ``status``…) are the computed columns of ``bulk.COLUMNS``.
"""

from __future__ import annotations

import json
import re
from typing import Optional

from .update import read_key, single_entrustment
from .vocab import CRM_FLOORS, CRM_OPTIONS

# -- attribute tags ------------------------------------------------------------------------

# (ID, Greek label as the CRM shows it, TagName). The CRM's 183 listing tags (read live, Nov 2026).
TAGS: list[tuple[int, str, str]] = [
    (1, 'Αποθήκη', 'StorageSpace'), (2, 'Ηλιακός', 'SolarHeater'), (3, 'Πόρτα Ασφαλείας', 'SecureDoor'),
    (4, 'Θέρμανση', 'HeatingType'), (5, 'Όροφος', 'FloorTypes'), (6, 'Υ/Δ', 'Bedrooms'),
    (7, 'Είδος/Θέσεις Parking', 'Parking'), (8, 'Βεράντες', 'Balconies'), (9, 'Θέα', 'WithView'),
    (10, 'Κατασκευή', 'YearBuilt'), (11, 'Κατάσταση', 'ConstructionStatus'), (12, 'Γωνιακό', 'InCorner'),
    (13, 'Πρόσοψης', 'InFront'), (14, 'Εντός Ζώνης', 'Zoned'), (15, 'Περιφραγμένο', 'Fenced'),
    (16, 'Επιπλωμένο', 'Furnished'), (17, 'Κάλυψη', 'CoverageSurfaceFactor'), (18, 'Πισίνα', 'SwimmingPool'),
    (19, 'Φωτεινό', 'Luminious'), (20, 'Ήσυχο', 'Quiet'), (21, 'Εντοιχισμένες Συσκευές', 'EnwallingAppliances'),
    (22, 'Πολυτελές', 'Luxurious'), (23, 'Δωμάτιο Υπηρεσίας', 'ServantRoom'), (24, 'Διαμορφωμένος Χώρος', 'StructuredOfficeSpace'),
    (25, 'Βάθος', 'Depth'), (26, 'Γενικής Χρήσης', 'ForGeneralUse'), (27, 'Εμπορικό', 'Commercial'),
    (28, 'Βιομηχανικό', 'Industrial'), (29, 'Διαμπερές', 'Exposure'), (30, 'Ασανσέρ', 'Elevator'),
    (31, 'Πρόσοψη', 'FrontageMeters'), (32, 'Εντός Σχεδίου', 'UrbanPlanned'), (33, 'Υπό Ένταξη', 'UnderAccession'),
    (34, 'Εξ Aδιαιρέτου', 'Jointly'), (35, 'Άρτιο', 'Integral'), (36, 'Οικοδομήσιμο', 'Buildable'),
    (37, 'Πρόσβαση από', 'RoadAccessType'), (38, 'Παραθαλάσσιο (1η γραμμή)', 'Seafront'), (39, 'Αντιπαροχή Δεκτή', 'AcceptInducement'),
    (40, 'Αρδεύσιμο', 'Irrigable'), (41, 'Αυτόματη Πόρτα', 'AutomaticDoor'), (42, 'Φυλασόμενο', 'Guarded'),
    (43, 'Εσωτερικό', 'InternalPlot'), (44, 'Επιτρέπονται Κατοικίδια', 'PetsAllowed'), (45, 'Playroom', 'Playroom'),
    (46, 'Βιομηχανικό ρεύμα', 'IndustrialElectricity'), (47, 'Επίπεδα', 'Levels'), (48, 'Πλησίον', 'Pois'),
    (49, 'Τζάκι', 'FirePlace'), (50, 'Μπάνια', 'Bathrooms'), (51, 'WC', 'WC'),
    (52, 'Master', 'MasterBedrooms'), (53, 'Τιμή Συζητήσιμη', 'PriceIsNegotiable'), (54, 'Ευκαιρία', 'IsSpecialOffer'),
    (55, 'Ρετιρέ', 'Penthouse'), (56, 'Boiler', 'Boiler'), (57, 'Θυροτηλεόραση', 'VideoDoorbell'),
    (58, 'Τέντες', 'Tents'), (59, 'Κήπος', 'Garden'), (60, 'Ιδιόκτητη Ταράτσα', 'PrivateTerrace'),
    (61, 'Θερμοπρόσοψη', 'ExternalThermalInsulation'), (62, 'Διπλά Τζάμια', 'DoublePaneWindows'), (63, 'Ράμπα Αναπηρική', 'HandicapRamp'),
    (64, 'Χωρίς Κοινόχρηστα', 'WithoutCommuals'), (65, 'Τριφασικό Ρεύμα', 'ThreePhaseElectricity'), (66, 'Συναγερμός', 'Alarm'),
    (67, 'Κλιματισμός', 'AirCondition'), (68, 'Ενιαίος χώρος', 'OpenSpace'), (69, 'Δομημένη Καλωδίωση', 'StructuredWiring'),
    (70, 'Ράμπες Φόρτωσης', 'LoadingRamp'), (71, 'Βιομηχανικός Ανελκυστήρας', 'IndustrialElevator'), (72, 'Ηλεκτρικά Ρολά', 'RollingShutter'),
    (73, 'Με Εξοπλισμό', 'Equipped'), (74, 'Τρίφατσο', 'ThreeFaceRectangular'), (75, 'Φως', 'Electricity'),
    (76, 'Νερό', 'Water'), (77, 'Τηλέφωνο', 'Telephone'), (78, 'Πατάρι', 'StorageSpaceInHouse'),
    (79, 'Ανεξάρτητη Κουζίνα', 'SeparateKitchen'), (80, 'Ενδοδαπέδια Θέρμανση', 'UnderfloorHeating'), (81, 'Barbeque', 'BBQ'),
    (82, 'Jacuzzi', 'Jacuzzi'), (83, 'Βεστιάριο', 'Cloakroom'), (84, 'Ξενώνας', 'Hostel'),
    (85, 'Γυμναστήριο', 'Gym'), (86, 'Χρηματοκιβώτιο', 'SafetyBox'), (87, 'Δορυφορική Σύνδεση', 'Satellite'),
    (88, 'Εσωτερικό Ασανσέρ', 'InternalElevator'), (89, 'Αλεξικέραυνο', 'LightingRod'), (90, 'Ενεργειακή Κλάση', 'Energy'),
    (91, 'Χώροι', 'Places'), (92, 'Συντελεστής Δόμησης', 'BuildingFactor'), (93, 'Parking', 'WithParking'),
    (94, 'Internet', 'Internet'), (95, 'Εμβαδόν Οικοπέδου', 'PlotSize'), (96, 'Εμβαδόν Κήπου', 'GardenSize'),
    (97, 'Εμβαδόν Μπαλκονιών', 'BalconySize'), (98, 'Εμβαδόν Ημιυπαίθριων', 'SemiOutdoorSpaceSize'), (99, 'Εμβαδόν Ταράτσας', 'TerraceSize'),
    (100, 'Έτος Ανακαίνισης', 'RenovationYear'), (101, 'Σίτες', 'DoorScreen'), (102, 'Κάμερες Ασφαλείας', 'SurveillanceCameras'),
    (103, 'Ημιυπαίθριοι Χώροι', 'SemiOutdoorSpace'), (104, 'Επενδυτικό', 'InvestmentProperty'), (105, 'Νυχτερινό Ρεύμα', 'NightElectricity'),
    (106, 'Εσωτερική Σκάλα', 'InternalStairs'), (107, 'Βαμμένο', 'Painted'), (108, 'Ψευδοροφή', 'FurredCeiling'),
    (109, 'Κατάλληλο για επαγγελματική στέγη', 'CommercialUse'), (110, 'Κατάλληλο για αγροτική χρήση', 'AgriculturalUse'), (111, 'Βραχυπρόθεσμη Ενοικίαση', 'ShortTermLease'),
    (112, 'Σαλόνι', 'LivingRoom'), (113, 'Κουζίνα', 'Kitchen'), (114, 'Χωλ', 'Hall'),
    (115, 'Χωρίς Μεσιτική Αμοιβή', 'NoAgentFee'), (116, 'Μέσο Θέρμανσης', 'HeatingMedium'), (117, 'Κουφώματα', 'Frames'),
    (118, 'Άδεια Οικοδομής', 'ConstructionPermit'), (119, 'Τύπος Δαπέδων', 'FlooringType'), (120, 'Ζώνη', 'Zone'),
    (121, 'Προσανατολισμός', 'Orientation'), (122, 'Κλίση', 'Slope'), (123, 'Μήκος Βιτρίνας', 'ShopWindowLength'),
    (124, 'Μήκος Πρόσοψης', 'FacadeLength'), (125, 'Ύψος Οροφής', 'CeilingHeight'), (126, 'Ελάχιστο ισόγειο', 'GroundFloorMinSize'),
    (127, 'Θέσεις στάθμευσης', 'ParkingLots'), (128, 'Τύπος Κλιματισμού', 'ACtype'), (129, 'Υπερυψωμένα δάπεδα', 'Raised Floors'),
    (130, 'Τύπος Καλωδίωσης', 'EthernetCable'), (131, 'Γεννήτρια', 'PowerGenerator'), (132, 'Υποσταθμός ΔΕΗ', 'PPCSubstation'),
    (133, 'Φορτίο Ανελκυστήρα', 'ElevatorLoad'), (134, 'Πυρόσβεση', 'FireProtection'), (135, 'Ανοιγόμενα παράθυρα', 'RecliningWindows'),
    (136, 'Ασφάλεια Φύλαξης', 'Security'), (137, 'Βαθμός Όχλησης', 'NuisanceCategory'), (138, 'Τύπος Κατασκευής', 'ConstructionType'),
    (139, 'Τύπος Ράμπας', 'RampType'), (140, 'Αντοχή Δαπέδων', 'FloorResistance'), (141, 'Επίγειες Πόρτες', 'GroundDoors'),
    (142, 'Κολώνες (Κάναβος)', 'Columns'), (143, 'Ισχύς Ρεύματος', 'ApparentPower'), (144, 'Εμβαδόν γραφείων', 'OfficeSpaceSize'),
    (145, 'Μηνιαία Κοινόχρηστα', 'MonthlyCommuals'), (146, 'Τύπος Κλιμακοστάσιου', 'StaircaseType'), (147, 'Ανελκυστήρες Διάταση ΑΜΕΑ', 'WheelchairLift'),
    (148, 'Εμβαδόν Αποθήκης', 'StorageSpaceSize'), (149, 'Υγειονομικού Ενδιαφέροντος', 'HealthInterest'), (150, 'Μεγάλες Βεράντες', 'LargeBalconies'),
    (151, 'Τύπος Parking', 'ParkingType'), (152, 'Χρήση Parking', 'ParkingUsage'), (153, 'Γερανογέφυρα', 'CraneGantry'),
    (154, 'Βάση Γερανογέφυρας', 'CraneGantryFoothold'), (155, 'Αύλιος Χώρος', 'CourtyardArea'), (156, 'Ύψος Οροφής Μεικτό', 'CeilingHeightGross'),
    (157, 'Δίνεται Τμηματικά', 'PartialOffer'), (158, 'Πυρανίχνευση', 'FireDetection'), (159, 'Εξαερισμός', 'Ventilation'),
    (160, 'Πρασιά', 'Lawn'), (161, 'Οπτική Ίνα', 'FTTH'), (162, 'Data Room', 'DataRoom'),
    (163, 'Αυτοτελές', 'Independent'), (164, 'Ελάχιστη Ανωδομή', 'MinSuperstructure'), (165, 'Κλίνες', 'Beds'),
    (166, 'Χρήση Γης', 'LandUsage'), (167, 'Κλιμακωτός ΣΔ', 'ScalableBuildingFactor'), (168, 'Με Κτίσμα', 'WithBuilding'),
    (169, 'Εμβαδόν Κτίσματος', 'BuildingSize'), (170, 'Υπόλοιπο Δόμησης', 'RestBuildAllowance'), (171, 'Κατάσταση Κτίσματος', 'BuildingCondition'),
    (172, 'Απόδοση', 'RentRatio'), (173, 'Δωμάτιο Πλυντηρίων', 'LaundryRoοm'), (174, 'Γραφείο', 'Office'),
    (175, 'Κελάρι', 'Cellar'), (176, 'Τύπος Μεζονέτας', 'MaisonetteType'), (177, 'Έλεγχος Πρόσβασης', 'AccessControl'),
    (178, 'Smart Home', 'SmartHome'), (179, '24η Φύλαξη', '24hGuard'), (180, 'Έξοδος Κινδύνου', 'EmergencyExit'),
    (181, 'Φορτιστής Αυτοκινήτου', 'EVCharger'), (182, 'Ιδιωτική Πισίνα', 'PrivatePool'), (183, 'Στάδιο Κατασκευής', 'ConstructionStage'),
]

# The panel's save gives these TypeIDs (everything else with a value of true is a yes/no tag, TypeID 4).
INT_TAG_NAMES = {
    "YearBuilt", "Bedrooms", "Beds", "Places", "Levels", "Bathrooms", "WC", "MasterBedrooms", "FrontageMeters",
    "PlotSize", "GardenSize", "BalconySize", "SemiOutdoorSpaceSize", "TerraceSize", "RenovationYear",
    "StorageSpaceSize", "BuildingSize", "RestBuildAllowance", "MonthlyCommuals", "OfficeSpaceSize", "ApparentPower",
    "FloorResistance", "Columns", "Lawn", "GroundDoors", "LoadingRamp", "ElevatorLoad", "ParkingLots",
    "MinSuperstructure", "GroundFloorMinSize", "Kitchen", "LivingRoom",
}
FLOAT_TAG_NAMES = {"ShopWindowLength", "FacadeLength", "CeilingHeight", "CeilingHeightGross", "CoverageSurfaceFactor",
                   "BuildingFactor", "RentRatio"}
TEXT_TAG_NAMES = {
    "ConstructionStatus", "HeatingType", "WithView", "Parking", "Depth", "Furnished", "RoadAccessType",
    "HeatingMedium", "Frames", "FlooringType", "Zone", "Orientation", "Slope", "StaircaseType", "Energy",
    "FireProtection", "RampType", "LandUsage", "CourtyardArea", "ConstructionType", "NuisanceCategory",
    "EthernetCable", "ScalableBuildingFactor", "BuildingCondition", "MaisonetteType", "ACtype", "ParkingType",
    "ConstructionStage", "ParkingUsage",
}
FLOOR_TAG = 5  # "Όροφος": one value from the floor list, with floor details (ExtraData) the form keeps
POIS_TAG = 48  # "Πλησίον": a list of places nearby, only shown
TYPE_IDS = {"number": 1, "decimal": 5, "choice": 2, "bool": 4}

# Allowed values of the fixed-list tags we know (the CRM form's own lists).
TAG_OPTIONS: dict[str, list[str]] = {
    "HeatingType": CRM_OPTIONS["heating_type"], "HeatingMedium": CRM_OPTIONS["heating_medium"],
    "Energy": CRM_OPTIONS["energy_class"], "ConstructionStatus": CRM_OPTIONS["condition"],
    "Furnished": CRM_OPTIONS["furnished"], "Parking": CRM_OPTIONS["parking"], "WithView": CRM_OPTIONS["view"],
    "Frames": CRM_OPTIONS["frames"], "FlooringType": CRM_OPTIONS["flooring"],
    "Orientation": CRM_OPTIONS["orientation"], "FloorTypes": CRM_FLOORS, "Zone": ["Οικιστική"],
}

# English names where the CRM's TagName does not read well.
_TAG_EN = {
    "Luminious": "Bright", "Exposure": "Dual aspect", "InCorner": "Corner", "InFront": "Front-facing",
    "WithView": "View", "Zoned": "Within zone", "Jointly": "Undivided share", "Integral": "Conforming plot",
    "Pois": "Nearby", "FloorTypes": "Floor", "MonthlyCommuals": "Monthly common charges",
    "WithoutCommuals": "No common charges", "LaundryRoοm": "Laundry room", "24hGuard": "24h guard",
    "Places": "Rooms", "Tents": "Awnings", "ConstructionStatus": "Condition", "Energy": "Energy class",
    "BBQ": "Barbecue", "FTTH": "Fibre (FTTH)", "ACtype": "Air conditioning type", "EVCharger": "EV charger",
    "PPCSubstation": "Power substation", "Kitchen": "Kitchens", "LivingRoom": "Living rooms",
    "WithParking": "Parking", "Parking": "Parking type / spaces", "SolarHeater": "Solar water heater",
    "SecureDoor": "Security door", "StorageSpaceInHouse": "Loft", "DoorScreen": "Insect screens",
    "Seafront": "Seafront (first line)", "AcceptInducement": "Antiparochi accepted", "IsSpecialOffer": "Special offer",
    "RentRatio": "Yield", "Bedrooms": "Bedrooms", "WC": "WC", "UrbanPlanned": "Within city plan",
    "EnwallingAppliances": "Built-in appliances", "ExternalThermalInsulation": "External insulation",
    "RollingShutter": "Electric shutters", "NightElectricity": "Night-rate electricity", "Raised Floors": "Raised floors",
    "StructuredOfficeSpace": "Fitted-out space", "InternalPlot": "Inner plot", "PriceIsNegotiable": "Price negotiable",
    "HandicapRamp": "Wheelchair ramp", "WheelchairLift": "Wheelchair lift", "MasterBedrooms": "Master bedrooms",
    "NoAgentFee": "No agent fee", "CommercialUse": "Suitable for professional use",
    "AgriculturalUse": "Suitable for farming", "ShortTermLease": "Short-term rental", "FurredCeiling": "False ceiling",
    "ThreeFaceRectangular": "Three-sided", "CoverageSurfaceFactor": "Coverage", "BuildingFactor": "Building factor",
    "ScalableBuildingFactor": "Stepped building factor", "RestBuildAllowance": "Remaining building allowance",
    "FrontageMeters": "Frontage (m)", "ApparentPower": "Power supply", "Columns": "Columns (grid)",
    "Lawn": "Front garden", "MinSuperstructure": "Minimum superstructure", "GroundFloorMinSize": "Minimum ground floor",
}


def _humanize(name: str) -> str:
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).split()
    text = " ".join(words)
    return text[:1].upper() + text[1:].lower() if text else name


def tag_kind(tag_name: str, tag_id: int) -> str:
    if tag_id == FLOOR_TAG:
        return "choice"
    if tag_id == POIS_TAG:
        return "list"
    if tag_name in INT_TAG_NAMES:
        return "number"
    if tag_name in FLOAT_TAG_NAMES:
        return "decimal"
    if tag_name in TEXT_TAG_NAMES:
        return "choice"
    return "bool"


TAG_BY_ID = {tid: (label, name, tag_kind(name, tid)) for tid, label, name in TAGS}

# -- edit form fields -----------------------------------------------------------------------

_LANGS = {"en": ("English", "Αγγλικά"), "ru": ("Russian", "Ρωσικά"), "cn": ("Chinese", "Κινεζικά"),
          "fr": ("French", "Γαλλικά"), "it": ("Italian", "Ιταλικά"), "il": ("Hebrew", "Εβραϊκά"),
          "de": ("German", "Γερμανικά"), "tr": ("Turkish", "Τουρκικά"), "es": ("Spanish", "Ισπανικά"),
          "ar": ("Arabic", "Αραβικά"), "ro": ("Romanian", "Ρουμανικά"), "bg": ("Bulgarian", "Βουλγαρικά"),
          "rs": ("Serbian", "Σερβικά"), "nl": ("Dutch", "Ολλανδικά")}

LISTING_TYPES = [("1", "Πώληση"), ("2", "Ενοικίαση"), ("3", "Αντιπαροχή")]

# Form key → (English, Greek, group, kind). Kinds: text, longtext, number, decimal, bool, choice, date.
FORM_FIELDS: dict[str, tuple[str, str, str, str]] = {
    "CurrentPrice": ("Price (€)", "Τιμή (€)", "price", "number"),
    "Size": ("Size (m²)", "Εμβαδόν (τ.μ.)", "price", "number"),
    "SizeBuildable": ("Buildable size (m²)", "Δομήσιμο εμβαδόν (τ.μ.)", "price", "number"),
    "PricePerBuildableSqm": ("Price per buildable m²", "Τιμή ανά δομήσιμο τ.μ.", "price", "number"),
    "ExchangePercentage": ("Antiparochi share (%)", "Ποσοστό αντιπαροχής (%)", "price", "decimal"),
    "HidePrice": ("Hide the price", "Απόκρυψη τιμής", "price", "bool"),
    "ListingTypeID": ("Sale / rent", "Σκοπός", "basic", "choice"),
    "Confidential": ("Confidential", "Εμπιστευτικό", "basic", "bool"),
    "EnergyPerformanceCertificate": ("Energy certificate no.", "Αριθμός ΠΕΑ", "basic", "text"),
    "Street_EL": ("Street", "Οδός", "location", "text"),
    "Street_EN": ("Street (English)", "Οδός (Αγγλικά)", "location", "text"),
    "Streetno": ("Street number", "Αριθμός", "location", "text"),
    "Zipcode": ("Postcode", "Τ.Κ.", "location", "text"),
    "PublicStreet": ("Public street", "Δημόσια οδός", "location", "text"),
    "FlatNo": ("Flat number", "Αριθμός διαμερίσματος", "location", "text"),
    "Latitudereal": ("Exact point: latitude", "Ακριβές σημείο: πλάτος", "map", "text"),
    "Longitudereal": ("Exact point: longitude", "Ακριβές σημείο: μήκος", "map", "text"),
    "Latitude": ("Public point: latitude", "Σημείο προβολής: πλάτος", "map", "text"),
    "Longitude": ("Public point: longitude", "Σημείο προβολής: μήκος", "map", "text"),
    "Distance": ("Public circle radius (km)", "Ακτίνα κύκλου προβολής (χλμ.)", "map", "text"),
    "Latitudemeet": ("Meeting point: latitude", "Σημείο συνάντησης: πλάτος", "map", "text"),
    "Longitudemeet": ("Meeting point: longitude", "Σημείο συνάντησης: μήκος", "map", "text"),
    "Addressmeet": ("Meeting point address", "Διεύθυνση συνάντησης", "map", "text"),
    "Description": ("Description", "Περιγραφή", "texts", "longtext"),
    "AutoDescription": ("Automatic description", "Αυτόματη περιγραφή", "texts", "longtext"),
    "MissingxeDescription": ("xe.gr description", "Περιγραφή xe.gr", "texts", "longtext"),
    "Adfooter": ("Ad footer", "Υποσέλιδο αγγελίας", "texts", "longtext"),
    "AutoBuild": ("Write titles automatically", "Αυτόματοι τίτλοι και περιγραφή", "texts", "bool"),
    "GenerateDescEn": ("Write the English description", "Αυτόματη αγγλική περιγραφή", "texts", "bool"),
    "Youtubeurl": ("YouTube link", "Σύνδεσμος YouTube", "media", "text"),
    "Vt360url": ("360° tour link", "Σύνδεσμος 360°", "media", "text"),
    "ExternalUrl": ("Presentation page link", "Σελίδα παρουσίασης", "media", "text"),
    "Guests": ("Guests", "Επισκέπτες", "rental", "number"),
    "Rentalperiod": ("Rental period", "Περίοδος μίσθωσης", "rental", "text"),
    "Vacationrental": ("Holiday rental", "Εξοχική μίσθωση", "rental", "bool"),
    "RentalDescr": ("Rental notes", "Σημειώσεις μίσθωσης", "rental", "text"),
    "Auction": ("Auction", "Πλειστηριασμός", "auction", "bool"),
    "AuctionID": ("Auction ID", "Κωδικός πλειστηριασμού", "auction", "text"),
    "AuctionInitialPrice": ("Auction starting price", "Τιμή πρώτης προσφοράς", "auction", "number"),
    "AuctionUrl": ("Auction link", "Σύνδεσμος πλειστηριασμού", "auction", "text"),
    "AuctionDate": ("Auction date", "Ημερομηνία πλειστηριασμού", "auction", "date"),
    "AuctionInfo": ("Auction info", "Πληροφορίες πλειστηριασμού", "auction", "text"),
    "ManagementStartDate": ("Management start", "Έναρξη διαχείρισης", "management", "date"),
    "ManagementEndDate": ("Management end", "Λήξη διαχείρισης", "management", "date"),
    "AnnualPayment": ("Annual payment", "Ετήσια αμοιβή", "management", "number"),
    "ManagedRenovation": ("Managed renovation", "Διαχείριση ανακαίνισης", "management", "bool"),
    "CadastreCheckStatus": ("Cadastre check", "Έλεγχος κτηματολογίου", "cadastre", "text"),
    "CadastreCheckDate": ("Cadastre check date", "Ημερομηνία ελέγχου κτηματολογίου", "cadastre", "date"),
    "CadastreCheckRemarks": ("Cadastre remarks", "Παρατηρήσεις κτηματολογίου", "cadastre", "text"),
    "BuildingManager": ("Building manager", "Διαχειριστής πολυκατοικίας", "other", "text"),
    "PublicServicesInfo": ("Utilities info", "Πληροφορίες παροχών", "other", "text"),
    "Maintenance": ("Maintenance", "Συντήρηση", "other", "text"),
    "Allow_Info_Disclosure": ("Details may be shared", "Επιτρέπεται γνωστοποίηση στοιχείων", "other", "bool"),
    "U_String_Field_1": ("Custom text", "Πεδίο κειμένου χρήστη", "other", "text"),
    "U_Int_Field_1": ("Custom number", "Αριθμητικό πεδίο χρήστη", "other", "number"),
    "U_Timestamp_Field_1": ("Custom date", "Πεδίο ημερομηνίας χρήστη", "other", "date"),
    **{f"Title_{code}": (f"Title ({en})", f"Τίτλος ({el})", "texts", "text")
       for code, (en, el) in {"el": ("Greek", "Ελληνικά"), **_LANGS}.items()},
    **{f"Description_{code}": (f"Description ({en})", f"Περιγραφή ({el})", "texts", "longtext")
       for code, (en, el) in _LANGS.items()},
    # Shown, never changed here: the location, the record's structure, and what has its own operation.
    "ItemTypeID": ("Property type (ID)", "Τύπος ακινήτου (ID)", "basic", "readonly"),
    "Statusid": ("Status (ID)", "Κατάσταση (ID)", "basic", "readonly"),
    "OwnerID": ("Responsible agent (ID)", "Υπεύθυνος (ID)", "basic", "readonly"),
    "ID": ("Listing ID", "ID ακινήτου", "other", "readonly"),
    "LocationID": ("Location ID", "ID τοποθεσίας", "location", "readonly"),
    "RegionID": ("Region ID", "ID περιφέρειας", "location", "readonly"),
    "CountyID": ("County ID", "ID νομού", "location", "readonly"),
    "CityID": ("Municipality ID", "ID δήμου", "location", "readonly"),
    "DistrictID": ("Neighbourhood ID", "ID περιοχής", "location", "readonly"),
    "RecordType": ("Record type", "Τύπος εγγραφής", "other", "readonly"),
    "PlaceAttrID": ("Place attribute", "Χαρακτηριστικό τοποθεσίας", "other", "readonly"),
    "ExternalPartnerID": ("External partner", "Εξωτερικός συνεργάτης", "other", "readonly"),
    "CadastreCheckAgent": ("Cadastre checked by (ID)", "Έλεγχος κτηματολογίου από (ID)", "cadastre", "readonly"),
}
# Form keys never shown as a field (records, lists, the code, the agents that have their own operation).
_HIDDEN_FORM = {"ListingCode", "UIPreferences", "ItemTypeIDs", "AttrIDs", "Leases", "ForceSelfOwner", "Tags",
                "AdditionalExternalPartnerIDs", "EntrustCust", "ServiceAgent", "PhotosAgent", "EntrustOrderAgent",
                "VideoAgent"}

# Values the CRM keeps by itself (ListingDetailsFull / the grid rows): key → (English, Greek, group, kind).
DETAIL_FIELDS: dict[str, tuple[str, str, str, str]] = {
    "ItemTypeDescription": ("Property type", "Τύπος ακινήτου", "basic", "readonly"),
    "ListingTypeDescription": ("Sale / rent (name)", "Σκοπός (όνομα)", "basic", "readonly"),
    "Itemcategoryid": ("Category (ID)", "Κατηγορία (ID)", "basic", "readonly"),
    "PricePerSqm": ("Price per m² (exact)", "Τιμή ανά τ.μ. (ακριβής)", "price", "readonly"),
    "ListingRegion": ("Region", "Περιφέρεια", "location", "readonly"),
    "ListingCounty": ("County", "Νομός", "location", "readonly"),
    "ListingCity": ("Municipality", "Δήμος", "location", "readonly"),
    "ListingDistrict": ("Neighbourhood", "Περιοχή", "location", "readonly"),
    "ListingAddress": ("Address", "Διεύθυνση", "location", "readonly"),
    "LocDescription": ("Location description", "Περιγραφή τοποθεσίας", "location", "readonly"),
    "AddressValidated": ("Address checked", "Ελεγμένη διεύθυνση", "location", "readonly"),
    "CustName": ("Owner", "Ιδιοκτήτης", "owner", "readonly"),
    "CustMobile": ("Owner's mobile", "Κινητό ιδιοκτήτη", "owner", "readonly"),
    "CustID": ("Owner contact ID", "ID επαφής ιδιοκτήτη", "owner", "readonly"),
    "CustValidated": ("Owner checked", "Ελεγμένος ιδιοκτήτης", "owner", "readonly"),
    "CreateDate": ("Created", "Καταχώρηση", "dates", "readonly"),
    "LastModifiedDate": ("Last change", "Τελευταία αλλαγή", "dates", "readonly"),
    "LastContactDate": ("Last contact", "Τελευταία επικοινωνία", "dates", "readonly"),
    "LockDateFrom": ("Locked from", "Κλείδωμα από", "dates", "readonly"),
    "LockDateTo": ("Locked until", "Κλείδωμα έως", "dates", "readonly"),
    "CreatedBy": ("Created by", "Καταχωρήθηκε από", "basic", "readonly"),
    "Images": ("Photos", "Φωτογραφίες", "media", "readonly"),
    "ImagePath": ("Main photo", "Κύρια φωτογραφία", "media", "readonly"),
    "HasNotes": ("Has notes", "Έχει σημειώσεις", "basic", "readonly"),
    "TagScore": ("Details filled (%)", "Συμπλήρωση χαρακτηριστικών (%)", "basic", "readonly"),
    "CustomTitle": ("Custom title", "Προσαρμοσμένος τίτλος", "texts", "readonly"),
    "ListingUrl": ("Web address", "Διεύθυνση στο site", "media", "readonly"),
    "Siteonly": ("Website only", "Μόνο στο site", "sync", "readonly"),
    "NoDisplay": ("Hidden from the site", "Κρυφό από το site", "sync", "readonly"),
    "Sync": ("Portals on", "Συγχρονισμός", "sync", "readonly"),
    "Sync_XE": ("Sent to xe.gr", "Στο xe.gr", "sync", "readonly"),
    "Sync_Spitogatos": ("Sent to spitogatos.gr", "Στο spitogatos.gr", "sync", "readonly"),
    "Sync_State": ("Sync state", "Κατάσταση συγχρονισμού", "sync", "readonly"),
    "XeID": ("xe.gr ID", "ID xe.gr", "sync", "readonly"),
    "SpitogatosID": ("spitogatos.gr ID", "ID spitogatos.gr", "sync", "readonly"),
    "ParentListingCode": ("Parent listing", "Γονικό ακίνητο", "other", "readonly"),
    "Superstructure": ("Superstructure", "Ανωδομή", "other", "readonly"),
    **{k: (k.replace("Sync_", "Sent to "), k.replace("Sync_", "Στο "), "sync", "readonly")
       for k in ("Sync_Eakinita", "Sync_Spiti360", "Sync_RightMove", "Sync_Juwai", "Sync_IR", "Sync_JamesEdition",
                 "Sync_GreenAcres", "Sync_Immowelt", "Sync_Plotgr", "Sync_Prop360", "Sync_Petradaki", "Sync_GREI",
                 "Sync_Gate")},
}

# The owner link (Στοιχεία Ανάθεσης): key → (English, Greek, group, kind).
ENTRUST_FIELDS: dict[str, tuple[str, str, str, str]] = {
    "Comments": ("Assignment remarks (Παρατηρήσεις)", "Παρατηρήσεις ανάθεσης", "owner", "longtext"),
    "Instructions": ("Assignment directions (Οδηγίες)", "Οδηγίες ανάθεσης", "owner", "longtext"),
    "Pricestarting": ("Assignment starting price", "Αρχική τιμή ανάθεσης", "owner", "readonly"),
    "Creationdate": ("Assignment date", "Ημερομηνία ανάθεσης", "owner", "readonly"),
}

# The keys of an EstateSvc::SearchRequest row (read live): everything else needs ListingDetailsFull.
ROW_KEYS = {
    "Adagentcode", "AdditionalExternalPartnerIDs", "AddressValidated", "Addressmeet", "AllCities", "AllCounties",
    "AllDistricts", "AllOwners", "AllRegions", "AssistantSecretary", "AttrIDs", "Auction", "AuctionDate", "AuctionID",
    "AuctionInfo", "AuctionInitialPrice", "AuctionUrl", "AutoDescription", "Blacklist", "CadastreCheckAgent",
    "CadastreCheckDate", "CadastreCheckRemarks", "CadastreCheckStatus", "Cloned", "Clonesite1Display",
    "Clonesite2Display", "Confidential", "CountyID", "CreateDate", "CreatedBy", "CurrentPrice", "CustID", "CustMobile",
    "CustName", "CustValidated", "CustomTitle", "Description", "Distance", "EntrustmentDownPayment",
    "ExchangePercentage", "ExternalPartnerID", "ExternalUrl", "FlatNo", "Guests", "HasNotes", "HidePrice", "ID",
    "ImagePath", "ItemTypeDescription", "Itemcategory", "Itemcategoryid", "Keystag", "LastContactDate",
    "LastModifiedDate", "Latitude", "Latitudemeet", "Latitudereal", "ListingAddress", "ListingCity", "ListingCityID",
    "ListingCode", "ListingCounty", "ListingDistrict", "ListingDistrictID", "ListingRegion", "ListingType",
    "ListingTypeDescription", "ListingUrl", "Listingtypeid", "LocDescription", "LocDescriptionShort", "LockAgent",
    "LockDateFrom", "LockDateTo", "Longitude", "Longitudemeet", "Longitudereal", "NoDisplay", "OrderType", "OwnerID",
    "ParentListingCode", "Parentid", "PartAutoDescription", "PricePerBuildableSqm", "PricePerSqm", "PriorityAgent",
    "RecordType", "RegionID", "RentalDescr", "Rentalperiod", "Siteonly", "Size", "SizeBuildable", "Statusid",
    "Superstructure", "Sync", "Sync_Eakinita", "Sync_GREI", "Sync_Gate", "Sync_GreenAcres", "Sync_IR",
    "Sync_Immowelt", "Sync_JamesEdition", "Sync_Juwai", "Sync_Petradaki", "Sync_Plotgr", "Sync_Prop360",
    "Sync_RightMove", "Sync_Spiti360", "Sync_Spitogatos", "Sync_XE", "Tags", "UIPreferences", "U_Int_Field_1",
    "U_String_Field_1", "U_Timestamp_Field_1", "Usrid", "Vacationrental", "Vt360url", "Youtubeurl",
}

GROUPS: dict[str, tuple[str, str]] = {
    "basic": ("Main", "Βασικά"), "price": ("Price & size", "Τιμή & εμβαδόν"), "location": ("Location", "Τοποθεσία"),
    "owner": ("Owner & assignment", "Ιδιοκτήτης & ανάθεση"), "details": ("Details", "Χαρακτηριστικά"),
    "features": ("Amenities", "Παροχές"), "texts": ("Titles & descriptions", "Τίτλοι & περιγραφές"),
    "map": ("Map", "Χάρτης"), "media": ("Links & photos", "Σύνδεσμοι & φωτογραφίες"),
    "dates": ("Dates", "Ημερομηνίες"), "rental": ("Rental", "Μίσθωση"), "auction": ("Auction", "Πλειστηριασμός"),
    "management": ("Management", "Διαχείριση"), "cadastre": ("Cadastre", "Κτηματολόγιο"),
    "sync": ("Portals", "Πύλες"), "other": ("Other", "Άλλα"),
}

# Form fields that the computed columns already show (the column picker shows those instead).
_COLUMN_TWINS = {"CurrentPrice": "price", "Size": "size"}


def form_keys() -> list[str]:
    from .update import _form_keys
    return [k for k in _form_keys() if k not in _HIDDEN_FORM]


def field_info(key: str) -> Optional[dict]:
    """{key, en, el, group, kind, editable, in_row, options} of a field key, or None if unknown."""
    kind_of, _, name = key.partition(":")
    if not name:
        return None
    options: Optional[list[dict]] = None
    if kind_of == "f":
        if name in _HIDDEN_FORM:
            return None
        en_label, el_label, group, kind = FORM_FIELDS.get(name, (name, name, "other", "readonly"))
        in_row = read_key(name) in ROW_KEYS
        if name == "ListingTypeID":
            options = [{"value": v, "label": label} for v, label in LISTING_TYPES]
    elif kind_of == "d":
        en_label, el_label, group, kind = DETAIL_FIELDS.get(name, (name, name, "other", "readonly"))
        in_row = name in ROW_KEYS
    elif kind_of == "e":
        if name not in ENTRUST_FIELDS:
            return None
        en_label, el_label, group, kind = ENTRUST_FIELDS[name]
        in_row = False
    elif kind_of == "t":
        try:
            tag_id = int(name)
        except ValueError:
            return None
        if tag_id not in TAG_BY_ID:
            return None
        el_label, tag_name, kind = TAG_BY_ID[tag_id]
        en_label = _TAG_EN.get(tag_name) or _humanize(tag_name)
        group = "features" if kind == "bool" else "details"
        in_row = True  # the grid rows carry the tags that have a value (IncludeTags)
        if kind == "list":
            kind = "readonly"
        name_options = TAG_OPTIONS.get(tag_name)
        if name_options:
            options = [{"value": v, "label": v} for v in name_options]
    else:
        return None
    editable = kind != "readonly"
    return {"key": key, "en": en_label, "el": el_label, "group": group, "kind": kind if editable else "text",
            "editable": editable, "in_row": in_row, "options": options}


def catalog(computed: dict) -> list[dict]:
    """Every field: the computed columns first (``computed``: key → (English, Greek)), then the form fields,
    the owner link, the attribute tags and the values the CRM keeps by itself."""
    fields: list[dict] = []
    for key, (en_label, el_label) in computed.items():
        fields.append({"key": key, "en": en_label, "el": el_label, "group": "basic", "kind": "text", "editable": False,
                       "in_row": True, "options": None, "column": True})
    keys = [f"f:{k}" for k in form_keys()] + [f"e:{k}" for k in ENTRUST_FIELDS]
    keys += [f"t:{tid}" for tid, _, _ in sorted(TAGS, key=lambda t: t[1])]
    keys += [f"d:{k}" for k in DETAIL_FIELDS]
    for key in keys:
        info = field_info(key)
        if info:
            info["column"] = key[2:] not in _COLUMN_TWINS
            fields.append(info)
    return fields


# -- reading values ------------------------------------------------------------------------

def tag_values(record: dict, tag_id: int) -> list:
    return [t.get("TagValue") for t in record.get("Tags") or []
            if isinstance(t, dict) and _int(t.get("ID")) == tag_id and t.get("TagValue") not in (None, "", False)]


def raw_value(key: str, record: dict):
    """The value of a field on a record (a grid row, a ListingDetailsFull record, or both merged)."""
    kind_of, _, name = key.partition(":")
    if kind_of == "f":
        return record.get(read_key(name))
    if kind_of == "d":
        return record.get(name)
    if kind_of == "e":
        entrust = single_entrustment(record)
        return entrust.get(name) if entrust else None
    if kind_of == "t":
        values = tag_values(record, int(name))
        info = TAG_BY_ID.get(int(name))
        if info and info[2] == "bool":
            return bool(values) and str(values[0]).lower() == "true"
        if not values:
            return None
        return values[0] if len(values) == 1 else values
    return None


def display(key: str, value, lang: str = "el", context: Optional[dict] = None):
    """A value as the table and the .xlsx file show it (numbers stay numbers)."""
    context = context or {}
    name = key.partition(":")[2]
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        if key.startswith("t:") and not value:
            return None
        return ("Ναι" if value else "Όχι") if lang == "el" else ("Yes" if value else "No")
    if name == "Images" and isinstance(value, list):
        return len(value)
    if name == "TagScore" and isinstance(value, dict):
        pct = value.get("Percentage")
        return round(pct * 100) if isinstance(pct, (int, float)) else None
    if name in ("CreatedBy", "OwnerID", "CadastreCheckAgent") and isinstance(value, int):
        return context.get("agents", {}).get(value, value)
    if name == "ListingTypeID":
        return dict(LISTING_TYPES).get(str(value), value)
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.]+Z?", value):
        return value[:10]
    if isinstance(value, str) and key.startswith("t:"):
        info = TAG_BY_ID.get(int(name))
        if info and info[2] in ("number", "decimal"):
            number = _float(value)
            if number is not None:
                return int(number) if number.is_integer() else number
    return value


def needs_detail(keys: list[str]) -> bool:
    """Whether any of these fields is missing from the grid rows (so ListingDetailsFull must be read)."""
    for key in keys:
        if ":" not in key:
            continue
        info = field_info(key)
        if info and not info["in_row"]:
            return True
    return False


def _int(value) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
