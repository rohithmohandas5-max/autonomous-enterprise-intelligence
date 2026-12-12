"""Static reference data used by the synthetic generator.

All brand, product and supplier names are fictional. Geography is real (countries and
regions) but the commercial figures attached to it are simulated.
"""

from __future__ import annotations

# country_code, country, region, customer weight, promised delivery days, mean transit days
GEOGRAPHY = [
    ("US", "United States", "North America", 0.28, 6, 3.2),
    ("CA", "Canada", "North America", 0.06, 7, 4.0),
    ("GB", "United Kingdom", "Europe", 0.09, 5, 2.6),
    ("DE", "Germany", "Europe", 0.09, 5, 2.4),
    ("FR", "France", "Europe", 0.07, 5, 2.8),
    ("ES", "Spain", "Europe", 0.04, 6, 3.3),
    ("IT", "Italy", "Europe", 0.04, 6, 3.5),
    ("NL", "Netherlands", "Europe", 0.03, 5, 2.2),
    ("SE", "Sweden", "Europe", 0.02, 6, 3.4),
    ("JP", "Japan", "Asia Pacific", 0.06, 6, 3.0),
    ("AU", "Australia", "Asia Pacific", 0.05, 8, 4.6),
    ("SG", "Singapore", "Asia Pacific", 0.02, 6, 2.9),
    ("KR", "South Korea", "Asia Pacific", 0.04, 6, 3.1),
    ("BR", "Brazil", "Latin America", 0.05, 12, 7.2),
    ("MX", "Mexico", "Latin America", 0.04, 10, 6.0),
    ("CL", "Chile", "Latin America", 0.02, 11, 6.8),
]

REGIONS = ["North America", "Europe", "Asia Pacific", "Latin America"]

# category: (sales share, (min price, max price), gross margin, base return rate, monthly seasonality 1..12)
CATEGORIES = {
    "Electronics": (0.22, (25, 900), 0.24, 0.06, [0.9, 0.8, 0.9, 0.9, 0.9, 0.95, 0.95, 1.0, 1.0, 1.05, 1.45, 1.7]),
    "Home & Kitchen": (0.16, (12, 260), 0.40, 0.04, [0.9, 0.9, 1.0, 1.05, 1.05, 1.0, 1.0, 1.0, 1.0, 1.0, 1.2, 1.35]),
    "Apparel": (0.18, (10, 160), 0.55, 0.14, [0.85, 0.85, 1.0, 1.05, 1.05, 1.0, 0.95, 1.0, 1.1, 1.05, 1.2, 1.3]),
    "Sports & Outdoors": (0.11, (12, 420), 0.38, 0.06, [0.75, 0.8, 1.0, 1.15, 1.3, 1.4, 1.35, 1.2, 0.95, 0.85, 0.9, 1.05]),
    "Beauty & Personal Care": (0.10, (6, 85), 0.60, 0.03, [0.95, 1.05, 1.0, 1.0, 1.05, 1.0, 1.0, 1.0, 1.0, 1.0, 1.15, 1.3]),
    "Toys & Games": (0.08, (8, 130), 0.45, 0.04, [0.6, 0.6, 0.7, 0.75, 0.8, 0.8, 0.85, 0.85, 0.9, 1.1, 1.8, 2.6]),
    "Office Supplies": (0.08, (4, 220), 0.35, 0.02, [1.1, 1.0, 1.0, 0.95, 0.9, 0.9, 1.0, 1.35, 1.3, 1.0, 0.9, 0.8]),
    "Books & Media": (0.07, (7, 65), 0.30, 0.02, [1.05, 0.95, 0.95, 0.95, 0.95, 1.0, 1.05, 1.05, 1.0, 1.0, 1.15, 1.4]),
}

PRODUCT_NOUNS = {
    "Electronics": ["Wireless Earbuds", "Bluetooth Speaker", "27in 4K Monitor", "Mechanical Keyboard", "USB-C Hub",
                    "Smartwatch", "10in Tablet", "HD Webcam", "Portable SSD 1TB", "Noise-Cancelling Headphones",
                    "Gaming Mouse", "Smart Plug 4-Pack", "E-Reader", "Action Camera", "Power Bank 20000mAh",
                    "Wi-Fi Mesh Router", "Laptop 14in", "Soundbar"],
    "Home & Kitchen": ["Chef Knife Set", "Cast Iron Skillet", "Air Fryer", "Espresso Machine", "Linen Bedding Set",
                       "Robot Vacuum", "Blender Pro", "Storage Bins 6-Pack", "Ceramic Dinnerware Set", "LED Desk Lamp",
                       "Electric Kettle", "Bath Towel Set", "Cookware Set 10pc", "Water Filter Pitcher"],
    "Apparel": ["Merino Crew Sweater", "Slim Chino Trousers", "Running Jacket", "Organic Cotton Tee", "Denim Jacket",
                "Wool Overcoat", "Trail Running Shoes", "Leather Belt", "Rain Shell", "Linen Shirt", "Hoodie Classic",
                "Yoga Leggings", "Canvas Sneakers", "Puffer Vest", "Ankle Boots", "Silk Scarf"],
    "Sports & Outdoors": ["2-Person Tent", "Yoga Mat Pro", "Adjustable Dumbbells", "Hiking Backpack 40L",
                          "Road Bike Helmet", "Insulated Water Bottle", "Camping Stove", "Resistance Band Set",
                          "Trekking Poles", "Sleeping Bag -5C", "Kayak Paddle", "Fitness Tracker Band"],
    "Beauty & Personal Care": ["Vitamin C Serum", "Electric Toothbrush", "Hair Dryer Ionic", "SPF50 Sunscreen",
                               "Beard Trimmer", "Hydrating Face Cream", "Shampoo & Conditioner Duo",
                               "Fragrance Eau de Parfum", "Makeup Brush Set", "Body Lotion"],
    "Toys & Games": ["Building Blocks 500pc", "Strategy Board Game", "RC Racing Car", "Plush Bear Large",
                     "Puzzle 1000pc", "STEM Robotics Kit", "Wooden Train Set", "Card Game Party Edition",
                     "Art & Craft Kit"],
    "Office Supplies": ["Ergonomic Office Chair", "Standing Desk Converter", "Gel Pens 24-Pack", "A4 Copy Paper Box",
                        "Laser Printer Toner", "Monitor Arm", "Notebook Set", "Label Maker", "Desk Organizer",
                        "Whiteboard 120x90"],
    "Books & Media": ["Data Science Handbook", "Mystery Novel Box Set", "Cookbook Seasonal", "Travel Guide Europe",
                      "Business Strategy Classic", "Children's Picture Book", "Vinyl Record Jazz Collection",
                      "History of Science"],
}

# Fictional brand names (deliberately not real companies)
BRANDS = ["Nordvik", "Aurelia", "Kestrel", "Lumora", "Bramblewood", "Vantor", "Quillon", "Solvane", "Tidemark",
          "Orrin & Co", "Halcyra", "Meridell", "Copperline", "Zephra", "Fenwick Labs"]

SUPPLIER_NAMES = [
    ("Shenzhen Brightway Manufacturing", "CN", 6), ("Taipei Precision Components", "TW", 5),
    ("Ho Chi Minh Apparel Works", "VN", 7), ("Dhaka Textile Partners", "BD", 8), ("Guangzhou Homeware Group", "CN", 6),
    ("Monterrey Industrial Supply", "MX", 3), ("Rotterdam Trading BV", "NL", 2), ("Bavaria Sport GmbH", "DE", 2),
    ("Milano Beauty Lab", "IT", 3), ("Osaka Electronics Trading", "JP", 4), ("Ohio Office Products", "US", 2),
    ("Lyon Paper & Print", "FR", 2), ("Seoul Cosmetics Co", "KR", 4), ("Melbourne Outdoor Gear", "AU", 4),
    ("Toronto Toy Makers", "CA", 3), ("Porto Publishing House", "PT", 3), ("Bangalore Components", "IN", 6),
    ("Krakow Furniture Works", "PL", 3),
]

# Supplier index ranges per category (which suppliers produce which category)
CATEGORY_SUPPLIERS = {
    "Electronics": [0, 1, 9, 16],
    "Home & Kitchen": [4, 6, 17],
    "Apparel": [2, 3, 6],
    "Sports & Outdoors": [7, 13, 4],
    "Beauty & Personal Care": [8, 12],
    "Toys & Games": [14, 4, 0],
    "Office Supplies": [10, 11, 17],
    "Books & Media": [15, 11],
}

SALES_CHANNELS = [
    ("WEB", "Online Store", "Direct", "Company-operated e-commerce website"),
    ("APP", "Mobile App", "Direct", "Company iOS/Android application"),
    ("MKT", "Marketplace", "Indirect", "Third-party marketplace storefronts"),
    ("RTL", "Retail Partner", "Indirect", "Orders placed through partner retail stores"),
]

# marketing channel: (relative acquisition efficiency, customer lifetime factor, typical daily spend per region in USD)
MARKETING_CHANNELS = {
    "Paid Search": (0.040, 1.00, 70.0),
    "Paid Social": (0.034, 0.80, 60.0),
    "Email": (0.050, 1.25, 12.0),
    "Display": (0.020, 0.85, 35.0),
    "Affiliate": (0.036, 0.70, 30.0),
}
ORGANIC_CHANNELS = {"Organic Search": 1.15, "Referral": 1.30, "Direct": 1.05}

SEGMENTS = {
    # segment: (share, order-rate factor, basket-size factor, lifetime factor)
    "Consumer": (0.80, 1.00, 1.00, 1.00),
    "Small Business": (0.15, 1.35, 1.6, 1.25),
    "Corporate": (0.05, 1.80, 2.6, 1.50),
}

PAYMENT_METHODS = ["Credit Card", "Debit Card", "PayPal", "Bank Transfer", "Buy Now Pay Later", "Gift Card"]

RETURN_REASONS = ["Defective", "Damaged in Transit", "Wrong Size/Fit", "Not as Described", "Changed Mind",
                  "Late Delivery"]
