import os 
import re 
import certifi
import airportsdata
import pycountry
import requests
from dotenv import load_dotenv

load_dotenv()

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

API_KEY = os.getenv("AVIATIONSTACK_API_KEY")

# Default origin when user says only destination, e.g. "Japan trip"
# Accepts either an IATA code (e.g. "DEL") or city/country name (e.g. "Delhi", "India").
# Normalized to a 3-letter IATA code below after AIRPORTS/CITY maps are loaded.
RAW_DEFAULT_ORIGIN = os.getenv("DEFAULT_ORIGIN_IATA", "DEL")
DEFAULT_ORIGIN_IATA = "DEL"
DEFAULT_ORIGIN_COUNTRY = "India"


BASE_URL = "https://api.aviationstack.com/v1/flights"


AIRPORTS = airportsdata.load("IATA")

COUNTRY_ALIASES = {
    # United States
    "usa": "US",
    "u.s.a": "US",
    "u.s.": "US",
    "us": "US",
    "america": "US",
    "united states": "US",
    "united states of america": "US",

    # United Kingdom
    "uk": "GB",
    "u.k.": "GB",
    "gb": "GB",
    "great britain": "GB",
    "britain": "GB",
    "british": "GB",
    "united kingdom": "GB",
    "england": "GB",
    "scotland": "GB",
    "wales": "GB",
    "northern ireland": "GB",

    # United Arab Emirates
    "uae": "AE",
    "u.a.e.": "AE",
    "united arab emirates": "AE",
    "emirates": "AE",
    "dubai": "AE",
    "abu dhabi": "AE",

    # India
    "india": "IN",
    "bharat": "IN",
    "hindustan": "IN",
    "ind": "IN",

    # Canada
    "canada": "CA",
    "can": "CA",

    # Australia
    "australia": "AU",
    "aus": "AU",

    # New Zealand
    "new zealand": "NZ",
    "nz": "NZ",

    # China
    "china": "CN",
    "prc": "CN",
    "people's republic of china": "CN",
    "mainland china": "CN",

    # Japan
    "japan": "JP",
    "nippon": "JP",

    # South Korea
    "south korea": "KR",
    "republic of korea": "KR",
    "rok": "KR",
    "korea, republic of": "KR",

    # North Korea
    "north korea": "KP",
    "dprk": "KP",
    "democratic people's republic of korea": "KP",

    # Singapore
    "singapore": "SG",
    "sg": "SG",

    # Thailand
    "thailand": "TH",
    "thai": "TH",

    # Malaysia
    "malaysia": "MY",
    "mys": "MY",

    # Indonesia
    "indonesia": "ID",
    "indo": "ID",

    # Philippines
    "philippines": "PH",
    "ph": "PH",

    # Vietnam
    "vietnam": "VN",
    "viet nam": "VN",

    # Pakistan
    "pakistan": "PK",
    "pak": "PK",

    # Bangladesh
    "bangladesh": "BD",
    "bd": "BD",

    # Sri Lanka
    "sri lanka": "LK",
    "ceylon": "LK",

    # Nepal
    "nepal": "NP",

    # Bhutan
    "bhutan": "BT",

    # Maldives
    "maldives": "MV",

    # Germany
    "germany": "DE",
    "deutschland": "DE",

    # France
    "france": "FR",

    # Italy
    "italy": "IT",
    "italia": "IT",

    # Spain
    "spain": "ES",
    "espana": "ES",
    "españa": "ES",

    # Portugal
    "portugal": "PT",

    # Netherlands
    "netherlands": "NL",
    "holland": "NL",
    "the netherlands": "NL",

    # Belgium
    "belgium": "BE",

    # Switzerland
    "switzerland": "CH",
    "swiss": "CH",
    "schweiz": "CH",

    # Austria
    "austria": "AT",

    # Ireland
    "ireland": "IE",
    "eire": "IE",

    # Greece
    "greece": "GR",
    "hellas": "GR",

    # Turkey
    "turkey": "TR",
    "türkiye": "TR",
    "turkiye": "TR",

    # Russia
    "russia": "RU",
    "russian federation": "RU",

    # Ukraine
    "ukraine": "UA",

    # Poland
    "poland": "PL",

    # Sweden
    "sweden": "SE",

    # Norway
    "norway": "NO",

    # Denmark
    "denmark": "DK",

    # Finland
    "finland": "FI",

    # Iceland
    "iceland": "IS",

    # Czech Republic
    "czech republic": "CZ",
    "czechia": "CZ",

    # Romania
    "romania": "RO",

    # Hungary
    "hungary": "HU",

    # Croatia
    "croatia": "HR",

    # Serbia
    "serbia": "RS",

    # Bulgaria
    "bulgaria": "BG",

    # South Africa
    "south africa": "ZA",
    "rsa": "ZA",

    # Egypt
    "egypt": "EG",

    # Morocco
    "morocco": "MA",

    # Nigeria
    "nigeria": "NG",

    # Kenya
    "kenya": "KE",

    # Ethiopia
    "ethiopia": "ET",

    # Ghana
    "ghana": "GH",

    # Tanzania
    "tanzania": "TZ",

    # Uganda
    "uganda": "UG",

    # Saudi Arabia
    "saudi arabia": "SA",
    "ksa": "SA",
    "kingdom of saudi arabia": "SA",

    # Qatar
    "qatar": "QA",

    # Kuwait
    "kuwait": "KW",

    # Oman
    "oman": "OM",

    # Bahrain
    "bahrain": "BH",

    # Israel
    "israel": "IL",

    # Jordan
    "jordan": "JO",

    # Iran
    "iran": "IR",
    "islamic republic of iran": "IR",

    # Iraq
    "iraq": "IQ",

    # Brazil
    "brazil": "BR",
    "brasil": "BR",

    # Argentina
    "argentina": "AR",

    # Mexico
    "mexico": "MX",
    "méxico": "MX",

    # Colombia
    "colombia": "CO",

    # Chile
    "chile": "CL",

    # Peru
    "peru": "PE",
    "perú": "PE",

    # Venezuela
    "venezuela": "VE",

    # Ecuador
    "ecuador": "EC",

    # Uruguay
    "uruguay": "UY",

    # Paraguay
    "paraguay": "PY",

    # Bolivia
    "bolivia": "BO",

    # Cuba
    "cuba": "CU",

    # Jamaica
    "jamaica": "JM",

    # Dominican Republic
    "dominican republic": "DO",

    # Costa Rica
    "costa rica": "CR",

    # Panama
    "panama": "PA",
    "panamá": "PA",

    # Guatemala
    "guatemala": "GT",

    # Afghanistan
    "afghanistan": "AF",

    # Myanmar
    "myanmar": "MM",
    "burma": "MM",

    # Cambodia
    "cambodia": "KH",

    # Laos
    "laos": "LA",
    "lao pdr": "LA",

    # Mongolia
    "mongolia": "MN",

    # Taiwan
    "taiwan": "TW",
    "republic of china": "TW",

    # Hong Kong
    "hong kong": "HK",
    "hk": "HK",

    # Macau
    "macau": "MO",
    "macao": "MO",

    # Cyprus
    "cyprus": "CY",

    # Luxembourg
    "luxembourg": "LU",

    # Malta
    "malta": "MT",

    # Estonia
    "estonia": "EE",

    # Latvia
    "latvia": "LV",

    # Lithuania
    "lithuania": "LT",

    # Slovakia
    "slovakia": "SK",

    # Slovenia
    "slovenia": "SI",

    # Albania
    "albania": "AL",

    # Bosnia and Herzegovina
    "bosnia": "BA",
    "bosnia and herzegovina": "BA",

    # Montenegro
    "montenegro": "ME",

    # North Macedonia
    "north macedonia": "MK",
    "macedonia": "MK",

    # Moldova
    "moldova": "MD",

    # Belarus
    "belarus": "BY",

    # Azerbaijan
    "azerbaijan": "AZ",

    # Armenia
    "armenia": "AM",

    # Georgia
    "georgia": "GE",

    # Kazakhstan
    "kazakhstan": "KZ",

    # Uzbekistan
    "uzbekistan": "UZ",

    # Kyrgyzstan
    "kyrgyzstan": "KG",

    # Tajikistan
    "tajikistan": "TJ",

    # Turkmenistan
    "turkmenistan": "TM",

    # Senegal
    "senegal": "SN",

    # Algeria
    "algeria": "DZ",

    # Tunisia
    "tunisia": "TN",

    # Libya
    "libya": "LY",

    # Sudan
    "sudan": "SD",

    # Rwanda
    "rwanda": "RW",

    # Zimbabwe
    "zimbabwe": "ZW",

    # Zambia
    "zambia": "ZM",

    # Botswana
    "botswana": "BW",

    # Namibia
    "namibia": "NA",

    # Mauritius
    "mauritius": "MU",

    # Madagascar
    "madagascar": "MG",

    # Seychelles
    "seychelles": "SC",

    # Fiji
    "fiji": "FJ",

    # Papua New Guinea
    "papua new guinea": "PG",

    # Samoa
    "samoa": "WS",

    # Tonga
    "tonga": "TO",

    # Vanuatu
    "vanuatu": "VU",
}

COUNTRY_MAIN_AIRPORT = {
    # Asia
    "AF": "KBL",  # Afghanistan
    "BD": "DAC",  # Bangladesh
    "BT": "PBH",  # Bhutan
    "BN": "BWN",  # Brunei
    "KH": "PNH",  # Cambodia
    "CN": "PEK",  # China
    "HK": "HKG",  # Hong Kong
    "IN": "DEL",  # India
    "ID": "CGK",  # Indonesia
    "JP": "NRT",  # Japan
    "KZ": "ALA",  # Kazakhstan
    "KP": "FNJ",  # North Korea
    "KR": "ICN",  # South Korea
    "KG": "FRU",  # Kyrgyzstan
    "LA": "VTE",  # Laos
    "MO": "MFM",  # Macau
    "MY": "KUL",  # Malaysia
    "MV": "MLE",  # Maldives
    "MN": "UBN",  # Mongolia
    "MM": "RGN",  # Myanmar
    "NP": "KTM",  # Nepal
    "PK": "ISB",  # Pakistan
    "PH": "MNL",  # Philippines
    "SG": "SIN",  # Singapore
    "LK": "CMB",  # Sri Lanka
    "TW": "TPE",  # Taiwan
    "TJ": "DYU",  # Tajikistan
    "TH": "BKK",  # Thailand
    "TL": "DIL",  # Timor-Leste
    "TM": "ASB",  # Turkmenistan
    "UZ": "TAS",  # Uzbekistan
    "VN": "SGN",  # Vietnam

    # Middle East
    "AE": "DXB",  # United Arab Emirates
    "BH": "BAH",  # Bahrain
    "CY": "LCA",  # Cyprus
    "IR": "IKA",  # Iran
    "IQ": "BGW",  # Iraq
    "IL": "TLV",  # Israel
    "JO": "AMM",  # Jordan
    "KW": "KWI",  # Kuwait
    "LB": "BEY",  # Lebanon
    "OM": "MCT",  # Oman
    "QA": "DOH",  # Qatar
    "SA": "RUH",  # Saudi Arabia
    "SY": "DAM",  # Syria
    "TR": "IST",  # Turkey
    "YE": "SAH",  # Yemen

    # Europe
    "AL": "TIA",  # Albania
    "AD": "LEU",  # Andorra
    "AT": "VIE",  # Austria
    "BY": "MSQ",  # Belarus
    "BE": "BRU",  # Belgium
    "BA": "SJJ",  # Bosnia and Herzegovina
    "BG": "SOF",  # Bulgaria
    "HR": "ZAG",  # Croatia
    "CZ": "PRG",  # Czechia
    "DK": "CPH",  # Denmark
    "EE": "TLL",  # Estonia
    "FI": "HEL",  # Finland
    "FR": "CDG",  # France
    "DE": "FRA",  # Germany
    "GR": "ATH",  # Greece
    "HU": "BUD",  # Hungary
    "IS": "KEF",  # Iceland
    "IE": "DUB",  # Ireland
    "IT": "FCO",  # Italy
    "LV": "RIX",  # Latvia
    "LI": "ACH",  # Liechtenstein
    "LT": "VNO",  # Lithuania
    "LU": "LUX",  # Luxembourg
    "MT": "MLA",  # Malta
    "MD": "RMO",  # Moldova
    "MC": "NCE",  # Monaco
    "ME": "TGD",  # Montenegro
    "NL": "AMS",  # Netherlands
    "MK": "SKP",  # North Macedonia
    "NO": "OSL",  # Norway
    "PL": "WAW",  # Poland
    "PT": "LIS",  # Portugal
    "RO": "OTP",  # Romania
    "RU": "SVO",  # Russia
    "SM": "RMI",  # San Marino
    "RS": "BEG",  # Serbia
    "SK": "BTS",  # Slovakia
    "SI": "LJU",  # Slovenia
    "ES": "MAD",  # Spain
    "SE": "ARN",  # Sweden
    "CH": "ZRH",  # Switzerland
    "UA": "KBP",  # Ukraine
    "GB": "LHR",  # United Kingdom
    "VA": "FCO",  # Vatican City

    # North America
    "AG": "ANU",  # Antigua and Barbuda
    "BS": "NAS",  # Bahamas
    "BB": "BGI",  # Barbados
    "BZ": "BZE",  # Belize
    "CA": "YYZ",  # Canada
    "CR": "SJO",  # Costa Rica
    "CU": "HAV",  # Cuba
    "DM": "DOM",  # Dominica
    "DO": "SDQ",  # Dominican Republic
    "SV": "SAL",  # El Salvador
    "GD": "GND",  # Grenada
    "GT": "GUA",  # Guatemala
    "HT": "PAP",  # Haiti
    "HN": "SAP",  # Honduras
    "JM": "KIN",  # Jamaica
    "MX": "MEX",  # Mexico
    "NI": "MGA",  # Nicaragua
    "PA": "PTY",  # Panama
    "KN": "SKB",  # Saint Kitts and Nevis
    "LC": "UVF",  # Saint Lucia
    "VC": "SVD",  # Saint Vincent and the Grenadines
    "TT": "POS",  # Trinidad and Tobago
    "US": "JFK",  # United States

    # South America
    "AR": "EZE",  # Argentina
    "BO": "VVI",  # Bolivia
    "BR": "GRU",  # Brazil
    "CL": "SCL",  # Chile
    "CO": "BOG",  # Colombia
    "EC": "UIO",  # Ecuador
    "GY": "GEO",  # Guyana
    "PY": "ASU",  # Paraguay
    "PE": "LIM",  # Peru
    "SR": "PBM",  # Suriname
    "UY": "MVD",  # Uruguay
    "VE": "CCS",  # Venezuela

    # Africa
    "DZ": "ALG",  # Algeria
    "AO": "LAD",  # Angola
    "BJ": "COO",  # Benin
    "BW": "GBE",  # Botswana
    "BF": "OUA",  # Burkina Faso
    "BI": "BJM",  # Burundi
    "CV": "RAI",  # Cabo Verde
    "CM": "DLA",  # Cameroon
    "CF": "BGF",  # Central African Republic
    "TD": "NDJ",  # Chad
    "KM": "HAH",  # Comoros
    "CG": "BZV",  # Republic of the Congo
    "CD": "FIH",  # Democratic Republic of the Congo
    "CI": "ABJ",  # Ivory Coast
    "DJ": "JIB",  # Djibouti
    "EG": "CAI",  # Egypt
    "GQ": "SSG",  # Equatorial Guinea
    "ER": "ASM",  # Eritrea
    "SZ": "SHO",  # Eswatini
    "ET": "ADD",  # Ethiopia
    "GA": "LBV",  # Gabon
    "GM": "BJL",  # Gambia
    "GH": "ACC",  # Ghana
    "GN": "CKY",  # Guinea
    "GW": "OXB",  # Guinea-Bissau
    "KE": "NBO",  # Kenya
    "LS": "MSU",  # Lesotho
    "LR": "ROB",  # Liberia
    "LY": "MJI",  # Libya
    "MG": "TNR",  # Madagascar
    "MW": "LLW",  # Malawi
    "ML": "BKO",  # Mali
    "MR": "NKC",  # Mauritania
    "MU": "MRU",  # Mauritius
    "MA": "CMN",  # Morocco
    "MZ": "MPM",  # Mozambique
    "NA": "WDH",  # Namibia
    "NE": "NIM",  # Niger
    "NG": "LOS",  # Nigeria
    "RW": "KGL",  # Rwanda
    "ST": "TMS",  # Sao Tome and Principe
    "SN": "DSS",  # Senegal
    "SC": "SEZ",  # Seychelles
    "SL": "FNA",  # Sierra Leone
    "SO": "MGQ",  # Somalia
    "ZA": "JNB",  # South Africa
    "SS": "JUB",  # South Sudan
    "SD": "PZU",  # Sudan
    "TZ": "DAR",  # Tanzania
    "TG": "LFW",  # Togo
    "TN": "TUN",  # Tunisia
    "UG": "EBB",  # Uganda
    "ZM": "LUN",  # Zambia
    "ZW": "HRE",  # Zimbabwe

    # Oceania
    "AU": "SYD",  # Australia
    "FJ": "NAN",  # Fiji
    "KI": "TRW",  # Kiribati
    "MH": "MAJ",  # Marshall Islands
    "FM": "PNI",  # Micronesia
    "NR": "INU",  # Nauru
    "NZ": "AKL",  # New Zealand
    "PW": "ROR",  # Palau
    "PG": "POM",  # Papua New Guinea
    "WS": "APW",  # Samoa
    "SB": "HIR",  # Solomon Islands
    "TO": "TBU",  # Tonga
    "TV": "FUN",  # Tuvalu
    "VU": "VLI",  # Vanuatu
}

CITY_MAIN_AIRPORT = {
    # India
    "delhi": "DEL",
    "new delhi": "DEL",
    "mumbai": "BOM",
    "bombay": "BOM",
    "kolkata": "CCU",
    "calcutta": "CCU",
    "chennai": "MAA",
    "madras": "MAA",
    "bangalore": "BLR",
    "bengaluru": "BLR",
    "hyderabad": "HYD",
    "pune": "PNQ",
    "ahmedabad": "AMD",
    "jaipur": "JAI",
    "lucknow": "LKO",
    "varanasi": "VNS",
    "banaras": "VNS",
    "kochi": "COK",
    "cochin": "COK",
    "goa": "GOI",
    "panaji": "GOI",
    "thiruvananthapuram": "TRV",
    "trivandrum": "TRV",
    "indore": "IDR",
    "bhopal": "BHO",
    "patna": "PAT",
    "ranchi": "IXR",
    "guwahati": "GAU",
    "chandigarh": "IXC",
    "amritsar": "ATQ",
    "srinagar": "SXR",
    "jammu": "IXJ",
    "udaipur": "UDR",
    "jodhpur": "JDH",
    "surat": "STV",
    "nagpur": "NAG",
    "visakhapatnam": "VTZ",
    "vizag": "VTZ",
    "coimbatore": "CJB",
    "madurai": "IXM",
    "mangalore": "IXE",
    "mangaluru": "IXE",
    "bhubaneswar": "BBI",
    "agartala": "IXA",
    "dehradun": "DED",
    "shimla": "SLV",
    "leh": "IXL",
    "aurangabad": "IXU",
    "rajkot": "HSR",
    "tiruchirappalli": "TRZ",
    "trichy": "TRZ",

    # Bangladesh
    "dhaka": "DAC",
    "chittagong": "CGP",
    "chattogram": "CGP",
    "sylhet": "ZYL",
    "cox's bazar": "CXB",

    # Japan
    "tokyo": "NRT",
    "osaka": "KIX",
    "kyoto": "KIX",
    "narita": "NRT",
    "haneda": "HND",
    "sapporo": "CTS",
    "fukuoka": "FUK",
    "nagoya": "NGO",
    "hiroshima": "HIJ",
    "okinawa": "OKA",
    "naha": "OKA",

    # China
    "beijing": "PEK",
    "shanghai": "PVG",
    "guangzhou": "CAN",
    "shenzhen": "SZX",
    "chengdu": "CTU",
    "chongqing": "CKG",
    "hangzhou": "HGH",
    "nanjing": "NKG",
    "wuhan": "WUH",
    "xian": "XIY",
    "xi'an": "XIY",
    "tianjin": "TSN",
    "kunming": "KMG",
    "qingdao": "TAO",
    "hong kong": "HKG",
    "macau": "MFM",

    # South Korea
    "seoul": "ICN",
    "incheon": "ICN",
    "busan": "PUS",
    "jeju": "CJU",
    "daegu": "TAE",

    # Southeast Asia
    "singapore": "SIN",
    "kuala lumpur": "KUL",
    "penang": "PEN",
    "johor bahru": "JHB",
    "langkawi": "LGK",
    "bangkok": "BKK",
    "phuket": "HKT",
    "chiang mai": "CNX",
    "pattaya": "UTP",
    "krabi": "KBV",
    "jakarta": "CGK",
    "bali": "DPS",
    "denpasar": "DPS",
    "surabaya": "SUB",
    "yogyakarta": "YIA",
    "manila": "MNL",
    "cebu": "CEB",
    "davao": "DVO",
    "ho chi minh city": "SGN",
    "saigon": "SGN",
    "hanoi": "HAN",
    "da nang": "DAD",
    "phnom penh": "PNH",
    "siem reap": "SAI",
    "vientiane": "VTE",
    "yangon": "RGN",
    "mandalay": "MDL",
    "bandar seri begawan": "BWN",
    "dili": "DIL",

    # Nepal and Bhutan
    "kathmandu": "KTM",
    "pokhara": "PKR",
    "bhairahawa": "BWA",
    "par o": "PBH",
    "paro": "PBH",

    # Middle East
    "dubai": "DXB",
    "abu dhabi": "AUH",
    "sharjah": "SHJ",
    "doha": "DOH",
    "riyadh": "RUH",
    "jeddah": "JED",
    "medina": "MED",
    "makkah": "JED",
    "muscat": "MCT",
    "kuwait city": "KWI",
    "manama": "BAH",
    "bahrain": "BAH",
    "tel aviv": "TLV",
    "amman": "AMM",
    "beirut": "BEY",
    "baghdad": "BGW",
    "tehran": "IKA",
    "istanbul": "IST",
    "ankara": "ESB",
    "antalya": "AYT",
    "bodrum": "BJV",
    "tbilisi": "TBS",
    "baku": "GYD",
    "yerevan": "EVN",
    "almaty": "ALA",
    "astana": "NQZ",
    "tashkent": "TAS",

    # Europe
    "london": "LHR",
    "paris": "CDG",
    "rome": "FCO",
    "milan": "MXP",
    "venice": "VCE",
    "florence": "FLR",
    "naples": "NAP",
    "berlin": "BER",
    "frankfurt": "FRA",
    "munich": "MUC",
    "hamburg": "HAM",
    "dusseldorf": "DUS",
    "amsterdam": "AMS",
    "rotterdam": "RTM",
    "brussels": "BRU",
    "zurich": "ZRH",
    "geneva": "GVA",
    "vienna": "VIE",
    "salzburg": "SZG",
    "madrid": "MAD",
    "barcelona": "BCN",
    "seville": "SVQ",
    "lisbon": "LIS",
    "porto": "OPO",
    "athens": "ATH",
    "santorini": "JTR",
    "mykonos": "JMK",
    "istanbul": "IST",
    "moscow": "SVO",
    "saint petersburg": "LED",
    "copenhagen": "CPH",
    "stockholm": "ARN",
    "oslo": "OSL",
    "helsinki": "HEL",
    "reykjavik": "KEF",
    "warsaw": "WAW",
    "prague": "PRG",
    "budapest": "BUD",
    "bucharest": "OTP",
    "sofia": "SOF",
    "zagreb": "ZAG",
    "belgrade": "BEG",
    "dublin": "DUB",
    "edinburgh": "EDI",
    "manchester": "MAN",
    "birmingham": "BHX",
    "glasgow": "GLA",
    "newcastle": "NCL",
    "nice": "NCE",
    "lyon": "LYS",
    "marseille": "MRS",
    "toulouse": "TLS",
    "bratislava": "BTS",
    "ljubljana": "LJU",
    "tirana": "TIA",
    "sarajevo": "SJJ",
    "skopje": "SKP",
    "podgorica": "TGD",
    "tallinn": "TLL",
    "riga": "RIX",
    "vilnius": "VNO",
    "luxembourg city": "LUX",

    # North America
    "new york": "JFK",
    "manhattan": "JFK",
    "los angeles": "LAX",
    "san francisco": "SFO",
    "san diego": "SAN",
    "san jose": "SJC",
    "chicago": "ORD",
    "boston": "BOS",
    "washington": "IAD",
    "washington dc": "IAD",
    "miami": "MIA",
    "orlando": "MCO",
    "las vegas": "LAS",
    "seattle": "SEA",
    "portland": "PDX",
    "dallas": "DFW",
    "houston": "IAH",
    "austin": "AUS",
    "atlanta": "ATL",
    "denver": "DEN",
    "phoenix": "PHX",
    "detroit": "DTW",
    "honolulu": "HNL",
    "toronto": "YYZ",
    "vancouver": "YVR",
    "montreal": "YUL",
    "calgary": "YYC",
    "ottawa": "YOW",
    "quebec city": "YQB",
    "mexico city": "MEX",
    "cancun": "CUN",
    "guadalajara": "GDL",
    "monterrey": "MTY",
    "havana": "HAV",
    "panama city": "PTY",
    "san jose costa rica": "SJO",
    "kingston": "KIN",
    "nassau": "NAS",

    # South America
    "sao paulo": "GRU",
    "rio de janeiro": "GIG",
    "brasilia": "BSB",
    "buenos aires": "EZE",
    "santiago": "SCL",
    "lima": "LIM",
    "bogota": "BOG",
    "medellin": "MDE",
    "cartagena": "CTG",
    "quito": "UIO",
    "guayaquil": "GYE",
    "caracas": "CCS",
    "montevideo": "MVD",
    "asuncion": "ASU",
    "la paz": "LPB",
    "santa cruz": "VVI",

    # Africa
    "cairo": "CAI",
    "alexandria": "HBE",
    "casablanca": "CMN",
    "marrakech": "RAK",
    "rabat": "RBA",
    "tunis": "TUN",
    "algiers": "ALG",
    "lagos": "LOS",
    "abuja": "ABV",
    "accra": "ACC",
    "nairobi": "NBO",
    "mombasa": "MBA",
    "addis ababa": "ADD",
    "dar es salaam": "DAR",
    "zanzibar": "ZNZ",
    "kampala": "EBB",
    "kigali": "KGL",
    "johannesburg": "JNB",
    "cape town": "CPT",
    "durban": "DUR",
    "mauritius": "MRU",
    "seychelles": "SEZ",
    "antananarivo": "TNR",
    "dakar": "DSS",
    "khartoum": "KRT",
    "maputo": "MPM",
    "luanda": "LAD",
    "harare": "HRE",
    "lusaka": "LUN",
    "windhoek": "WDH",
    "gaborone": "GBE",

    # Oceania
    "sydney": "SYD",
    "melbourne": "MEL",
    "brisbane": "BNE",
    "perth": "PER",
    "adelaide": "ADL",
    "canberra": "CBR",
    "gold coast": "OOL",
    "cairns": "CNS",
    "darwin": "DRW",
    "auckland": "AKL",
    "wellington": "WLG",
    "christchurch": "CHC",
    "queenstown": "ZQN",
    "fiji": "NAN",
    "nadi": "NAN",
    "suva": "SUV",
    "port moresby": "POM",
    "apia": "APW",
    "nukualofa": "TBU",
    "port vila": "VLI",
}

def clean_text(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text)
    stop_words = [
        "flight", "flights", "ticket", "tickets", "trip", "travel",
        "plan", "complete", "days", "day", "including", "hotel",
        "hotels", "sightseeing", "under", "budget", "info", "information"
    ]
    words = [w for w in text.split() if w not in stop_words]
    return " ".join(words).strip()



def country_name_to_code(text: str):
    text = clean_text(text)

    if text in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[text]

    try:
        country = pycountry.countries.lookup(text)
        return country.alpha_2
    except LookupError:
        pass

    # Detect country name inside longer text using word boundaries
    for country in sorted(pycountry.countries, key=lambda c: len(c.name), reverse=True):
        country_name = country.name.lower()
        if re.search(rf"\b{re.escape(country_name)}\b", text):
            return country.alpha_2

    for alias in sorted(COUNTRY_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", text):
            return COUNTRY_ALIASES[alias]

    return None



def airport_country_matches(airport: dict, country_code: str) -> bool:
    airport_country = str(airport.get("country", "")).upper().strip()

    if airport_country == country_code:
        return True

    try:
        country = pycountry.countries.get(alpha_2=country_code)
        if country and airport_country.lower() == country.name.lower():
            return True
    except Exception:
        pass

    return False




def get_best_airport_for_country(country_code: str):
    preferred = COUNTRY_MAIN_AIRPORT.get(country_code)

    if preferred and preferred in AIRPORTS:
        return preferred

    candidates = []

    for iata, airport in AIRPORTS.items():
        if not iata:
            continue

        if airport_country_matches(airport, country_code):
            name = str(airport.get("name", "")).lower()
            city = str(airport.get("city", "")).lower()

            score = 0

            if "international" in name:
                score += 50
            if "intl" in name:
                score += 40
            if "capital" in name:
                score += 20
            if city:
                score += 5

            candidates.append((score, iata))

    if not candidates:
        return None

    candidates.sort(reverse=True)
    return candidates[0][1]




def resolve_location_to_iata(location: str):
    """
    Converts country/city/airport/IATA into IATA code.

    Examples:
    Bangladesh -> DAC
    Japan -> NRT
    Dhaka -> DAC
    Tokyo -> NRT
    DAC -> DAC
    """

    if not location:
        return None

    raw_location = location.strip()

    # Direct IATA code
    if re.fullmatch(r"[A-Za-z]{3}", raw_location):
        code = raw_location.upper()
        if code in AIRPORTS:
            return code

    location_clean = clean_text(raw_location)

    if not location_clean:
        return None

    # City preferred airport
    if location_clean in CITY_MAIN_AIRPORT:
        return CITY_MAIN_AIRPORT[location_clean]

    # Country preferred airport
    country_code = country_name_to_code(location_clean)
    if country_code:
        airport = get_best_airport_for_country(country_code)
        if airport:
            return airport

    # Exact city match from airport database
    city_matches = []

    for iata, airport in AIRPORTS.items():
        city = str(airport.get("city", "")).lower().strip()
        name = str(airport.get("name", "")).lower().strip()

        score = 0

        if city == location_clean:
            score += 100
        elif location_clean in city:
            score += 70

        if location_clean in name:
            score += 50

        if "international" in name:
            score += 10

        if score > 0:
            city_matches.append((score, iata))

    if city_matches:
        city_matches.sort(reverse=True)
        return city_matches[0][1]

    return None




def find_location_mentions(query: str):
    """
    Finds country or city names inside a natural language query.
    """

    q = query.lower()
    mentions = []

    # Country aliases
    for alias in COUNTRY_ALIASES:
        if re.search(rf"\b{re.escape(alias)}\b", q):
            mentions.append(alias)

    # Country names from pycountry
    for country in pycountry.countries:
        name = country.name.lower()
        if len(name) >= 4 and re.search(rf"\b{re.escape(name)}\b", q):
            mentions.append(name)

    # City names from our preferred city map
    for city in CITY_MAIN_AIRPORT:
        if re.search(rf"\b{re.escape(city)}\b", q):
            mentions.append(city)

    # Remove duplicate while keeping order
    unique_mentions = []
    for item in mentions:
        if item not in unique_mentions:
            unique_mentions.append(item)

    return unique_mentions


def parse_route(query: str):
    """
    Returns:
    dep_iata, arr_iata

    Can return:
    None, None  -> global live flights
    DAC, NRT    -> filtered route
    DAC, None   -> all flights from DAC
    None, NRT   -> all flights to NRT
    """

    q = query.strip()
    q_lower = q.lower()

    # Global / all-country query
    global_keywords = [
        "all country",
        "all countries",
        "global flight",
        "global flights",
        "all flight",
        "all flights",
        "worldwide flight",
        "worldwide flights",
    ]

    if any(keyword in q_lower for keyword in global_keywords):
        return None, None

    # Direct IATA code route: DAC to NRT
    codes = re.findall(r"\b[A-Z]{3}\b", q)

    if len(codes) >= 2:
        dep = codes[0].upper()
        arr = codes[1].upper()
        return dep, arr

    # Pattern: from X to Y
    match = re.search(
        r"\bfrom\s+(.+?)\s+\bto\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at)\b|[.!?]|$)",
        q_lower,
    )

    if match:
        origin_text = match.group(1)
        dest_text = match.group(2)

        dep_iata = resolve_location_to_iata(origin_text)
        arr_iata = resolve_location_to_iata(dest_text)

        return dep_iata, arr_iata

    # Pattern: to Y from X
    match = re.search(
        r"\bto\s+(.+?)\s+\bfrom\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at)\b|[.!?]|$)",
        q_lower,
    )

    if match:
        dest_text = match.group(1)
        origin_text = match.group(2)

        dep_iata = resolve_location_to_iata(origin_text)
        arr_iata = resolve_location_to_iata(dest_text)

        return dep_iata, arr_iata

    # Normalize DEFAULT_ORIGIN_IATA so values like "Delhi" or "India" become "DEL"
    default_origin = get_default_origin_iata()

    # Pattern: flights from X
    match = re.search(
        r"\bfrom\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at|budget|starting|next|this)\b|[.!?]|$)",
        q_lower,
    )

    if match:
        origin_text = match.group(1)
        dep_iata = resolve_location_to_iata(origin_text)
        if dep_iata:
            return dep_iata, None

    # Pattern: trip/flights to X (no origin specified -> default to India / DEL)
    for match in re.finditer(
        r"\bto\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at|from|budget|starting|next|this)\b|[,.!?]|$)",
        q_lower,
    ):
        dest_text = match.group(1)
        arr_iata = resolve_location_to_iata(dest_text)
        if arr_iata:
            return default_origin, arr_iata

    # Fallback: find country/city mentions
    mentions = find_location_mentions(q)

    if len(mentions) >= 2:
        dep_iata = resolve_location_to_iata(mentions[0])
        arr_iata = resolve_location_to_iata(mentions[1])
        return dep_iata, arr_iata

    if len(mentions) == 1:
        arr_iata = resolve_location_to_iata(mentions[0])
        return default_origin, arr_iata

    return None, None


def get_default_origin_iata() -> str:
    resolved = resolve_location_to_iata(RAW_DEFAULT_ORIGIN)
    if resolved:
        return resolved
    return "DEL"


DEFAULT_ORIGIN_IATA = get_default_origin_iata()


def format_flight(flight: dict):
    airline = flight.get("airline", {}).get("name") or "Unknown airline"
    flight_number = flight.get("flight", {}).get("iata") or "Unknown flight number"
    status = flight.get("flight_status") or "Unknown"

    dep = flight.get("departure", {}) or {}
    arr = flight.get("arrival", {}) or {}

    dep_airport = dep.get("airport") or "Unknown departure airport"
    dep_iata = dep.get("iata") or "Unknown"
    dep_terminal = dep.get("terminal") or "N/A"
    dep_gate = dep.get("gate") or "N/A"
    dep_scheduled = dep.get("scheduled") or "Unknown"
    dep_delay = dep.get("delay")
    dep_delay_text = f"{dep_delay} minutes" if dep_delay is not None else "N/A"

    arr_airport = arr.get("airport") or "Unknown arrival airport"
    arr_iata = arr.get("iata") or "Unknown"
    arr_terminal = arr.get("terminal") or "N/A"
    arr_gate = arr.get("gate") or "N/A"
    arr_scheduled = arr.get("scheduled") or "Unknown"
    arr_delay = arr.get("delay")
    arr_delay_text = f"{arr_delay} minutes" if arr_delay is not None else "N/A"

    return f"""
Airline: {airline}
Flight: {flight_number}
Status: {status}

Departure:
- Airport: {dep_airport}
- IATA: {dep_iata}
- Terminal: {dep_terminal}
- Gate: {dep_gate}
- Scheduled: {dep_scheduled}
- Delay: {dep_delay_text}

Arrival:
- Airport: {arr_airport}
- IATA: {arr_iata}
- Terminal: {arr_terminal}
- Gate: {arr_gate}
- Scheduled: {arr_scheduled}
- Delay: {arr_delay_text}
""".strip()


def search_flights(query: str, limit: int = 10):
    if not API_KEY:
        return (
            "Flight API error: AVIATIONSTACK_API_KEY is missing.\n"
            "Please add this in your .env file:\n"
            "AVIATIONSTACK_API_KEY=your_api_key_here"
        )

    dep_iata, arr_iata = parse_route(query)
    default_origin = get_default_origin_iata()
    origin_context = ""
    explicit_origin = bool(
        re.search(r"\b(from|india|delhi|new delhi|del|bharat)\b", query.lower())
    )
    if dep_iata == default_origin and not explicit_origin:
        airport_info = AIRPORTS.get(dep_iata, {})
        city = airport_info.get("city") or "New Delhi"
        origin_context = (
            f"Note: No departure city was specified, so the default origin "
            f"{city}, {DEFAULT_ORIGIN_COUNTRY} ({dep_iata}) was assumed.\n\n"
        )

    params = {
        "access_key": API_KEY,
        "limit": min(limit, 100),
    }

    if dep_iata:
        params["dep_iata"] = dep_iata

    if arr_iata:
        params["arr_iata"] = arr_iata

    try:
        response = requests.get(BASE_URL, params=params, timeout=30)
        data = response.json()
    except requests.exceptions.RequestException as e:
        return f"{origin_context}Flight API request failed: {e}"
    except ValueError:
        return f"{origin_context}Flight API returned invalid JSON."

    if "error" in data:
        error = data["error"]
        return (
            f"{origin_context}"
            "Flight API error:\n"
            f"Code: {error.get('code', 'Unknown')}\n"
            f"Message: {error.get('message', 'Unknown error')}"
        )

    flight_data = data.get("data", [])

    if not flight_data:
        route_text = ""

        if dep_iata and arr_iata:
            route_text = f" for route {dep_iata} to {arr_iata}"
        elif dep_iata:
            route_text = f" from {dep_iata}"
        elif arr_iata:
            route_text = f" to {arr_iata}"

        return (
            f"{origin_context}"
            f"No live flight data found{route_text}.\n\n"
            "Note: AviationStack provides live/status flight data only, not ticket prices "
            "or future schedules. Do NOT invent flight numbers or exact departure times. "
            "For actual fares, use a pricing API such as Amadeus or search current fares."
        )

    route_info = "Global live flights"

    if dep_iata and arr_iata:
        route_info = f"Live flights from {dep_iata} to {arr_iata}"
    elif dep_iata:
        route_info = f"Live flights from {dep_iata}"
    elif arr_iata:
        route_info = f"Live flights to {arr_iata}"

    formatted_flights = [format_flight(flight) for flight in flight_data[:limit]]

    return f"{origin_context}{route_info}\n\n" + "\n\n---\n\n".join(formatted_flights)


if __name__ == "__main__":
    print(search_flights("Plan a 7 days trip to Japan"))
    print("\n" + "=" * 80 + "\n")
    print(search_flights("all country flight info"))