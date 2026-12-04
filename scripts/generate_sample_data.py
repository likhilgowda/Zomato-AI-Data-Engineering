"""Synthetic Zomato dataset generator.

Generates realistic, reproducible datasets in `data/raw/`:
1. `restaurants.csv` (5,000 rows)
2. `reviews.csv` (20,000 rows)

Run:
    python scripts/generate_sample_data.py
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = PROJECT_ROOT / "data" / "raw"

CITIES: dict[str, dict] = {
    "Bangalore": {
        "aliases": ["Bangalore", "Bengaluru", "bangalore", " Bangalore "],
        "lat": 12.9716,
        "lon": 77.5946,
        "localities": [
            "Indiranagar", "Koramangala", "HSR Layout", "Whitefield",
            "Jayanagar", "MG Road", "Malleshwaram", "JP Nagar",
            "Electronic City", "BTM Layout", "Sadashivanagar", "Church Street",
        ],
    },
    "Delhi": {
        "aliases": ["Delhi", "New Delhi", "delhi", " Delhi "],
        "lat": 28.6139,
        "lon": 77.2090,
        "localities": [
            "Connaught Place", "Hauz Khas", "Saket", "Khan Market",
            "Rajouri Garden", "Lajpat Nagar", "Vasant Kunj", "Greater Kailash",
            "Dwarka", "Chanakyapuri", "Rohini", "Karol Bagh",
        ],
    },
    "Mumbai": {
        "aliases": ["Mumbai", "mumbai", "Bombay"],
        "lat": 19.0760,
        "lon": 72.8777,
        "localities": [
            "Bandra West", "Andheri West", "Lower Parel", "Colaba",
            "Juhu", "Powai", "Worli", "Malad West", "Fort", "Dadar",
        ],
    },
    "Hyderabad": {
        "aliases": ["Hyderabad", "hyderabad"],
        "lat": 17.3850,
        "lon": 78.4867,
        "localities": [
            "Jubilee Hills", "Banjara Hills", "Gachibowli", "Madhapur",
            "Hitech City", "Kondapur", "Begumpet", "Secunderabad",
        ],
    },
    "Pune": {
        "aliases": ["Pune", "pune"],
        "lat": 18.5204,
        "lon": 73.8567,
        "localities": [
            "Koregaon Park", "Kalyani Nagar", "Viman Nagar", "Baner",
            "Hinjewadi", "Kothrud", "Shivaji Nagar", "Aundh",
        ],
    },
    "Chennai": {
        "aliases": ["Chennai", "chennai"],
        "lat": 13.0827,
        "lon": 80.2707,
        "localities": [
            "T. Nagar", "Adyar", "Anna Nagar", "Velachery",
            "Nungambakkam", "Mylapore", "Alwarpet", "Besant Nagar",
        ],
    },
    "Kolkata": {
        "aliases": ["Kolkata", "kolkata"],
        "lat": 22.5726,
        "lon": 88.3639,
        "localities": [
            "Park Street", "Salt Lake", "Ballygunge", "New Town",
            "Camac Street", "Gariahat", "Alipore", "Dum Dum",
        ],
    },
    "Jaipur": {
        "aliases": ["Jaipur", "jaipur"],
        "lat": 26.9124,
        "lon": 75.7873,
        "localities": [
            "C-Scheme", "Malviya Nagar", "Vaishali Nagar", "MI Road",
            "Raja Park", "Mansarovar", "Bani Park", "Tonk Road",
        ],
    },
}

CUISINE_POOL = [
    "North Indian", "South Indian", "Biryani", "Chinese", "Italian",
    "Continental", "Cafe", "Desserts", "Mughlai", "Street Food",
    "Fast Food", "Thai", "Japanese", "Seafood", "Bakery",
    "Healthy Food", "BBQ", "Rajasthani", "Kerala", "Pizza",
]

NAME_PREFIXES = [
    "The", "Royal", "Spice", "Urban", "Dakshin", "Bombay", "Saffron", "Copper",
    "Nawab's", "Bamboo", "Mint", "Curry", "Tandoor", "Bistro", "Masala",
    "Golden", "Velvet", "Heritage", "Olive", "Basil", "Pepper", "Coastal",
    "Grand", "Artisan", "Chai", "Dosa", "Kebab", "Biryani", "Brew", "Lotus",
]

NAME_CORES = [
    "Kitchen", "Darbar", "House", "Table", "Lounge", "Palette", "Courtyard",
    "Pavilion", "Express", "Junction", "Corner", "Grill", "Terrace", "Cafe",
    "Garden", "Story", "Factory", "Pot", "Bowl", "Bites", "Room", "Club",
    "Mahal", "Haveli", "Platter", "Roastery", "Bakehouse", "Eatery", "Cantina",
]

USER_FIRST_NAMES = [
    "Aarav", "Ananya", "Rohan", "Priya", "Vikram", "Sneha", "Karthik", "Meera",
    "Arjun", "Divya", "Siddharth", "Neha", "Aditya", "Pooja", "Rahul", "Kavya",
    "Nikhil", "Ishita", "Varun", "Riya", "Pranav", "Shreya", "Gaurav", "Aditi",
    "Manish", "Tanvi", "Suresh", "Deepika", "Kunal", "Nandini",
]

USER_LAST_INITIALS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

DISHES_BY_CUISINE: dict[str, list[str]] = {
    "Biryani": ["Hyderabadi dum biryani", "mutton biryani", "chicken 65 biryani", "paneer tikka biryani"],
    "North Indian": ["butter chicken", "dal makhani", "garlic naan", "paneer lababdar"],
    "South Indian": ["ghee roast dosa", "filter coffee", "idli sambar", "uttapam"],
    "Chinese": ["chilli chicken", "hakka noodles", "crispy corn", "dim sum platter"],
    "Italian": ["wood-fired margherita pizza", "truffle mushroom pasta", "tiramisu", "pesto risotto"],
    "Continental": ["grilled herb chicken", "loaded nachos", "baked mac and cheese", "caesar salad"],
    "Cafe": ["iced pour-over", "avocado toast", "hazelnut cappuccino", "blueberry cheesecake"],
    "Desserts": ["belgian waffle", "chocolate lava cake", "rasmalai tres leches", "gelato scoop"],
    "Mughlai": ["galouti kebab", "nihari", "chicken korma", "sheermal"],
    "Street Food": ["pani puri", "pav bhaji", "chole bhature", "vada pav"],
    "Fast Food": ["smash burger", "peri-peri fries", "crispy chicken wrap", "loaded tacos"],
    "Thai": ["green curry", "pad thai", "tom yum soup", "mango sticky rice"],
    "Japanese": ["salmon sushi", "tonkotsu ramen", "chicken katsu curry", "gyoza"],
    "Seafood": ["butter garlic prawns", "mangalorean fish curry", "grilled pomfret", "crab roast"],
    "Bakery": ["butter croissant", "almond danish", "sourdough loaf", "red velvet pastry"],
    "Healthy Food": ["quinoa buddha bowl", "protein smoothie", "grilled tofu salad", "overnight oats"],
    "BBQ": ["smoked brisket", "chargrilled chicken wings", "paneer skewers", "corn ribs"],
    "Rajasthani": ["dal baati churma", "laal maas", "gatte ki sabzi", "ghevar"],
    "Kerala": ["appam with stew", "malabar parotta", "beef fry", "meen moilee"],
    "Pizza": ["pepperoni sourdough pizza", "four-cheese pizza", "burrata flatbread", "garlic knots"],
}

POSITIVE_OPENERS = [
    "Had an unforgettable meal here—the {dish} was cooked to perfection and bursting with flavor.",
    "Absolutely loved the {dish}! Portions were generous and everything arrived piping hot.",
    "Easily one of the best spots in {locality} for {cuisine}; the {dish} stole the show.",
    "Great vibes, attentive staff, and an amazing {dish} that had us ordering seconds.",
    "Came for a quick dinner and was blown away by the fresh ingredients in the {dish}.",
]

POSITIVE_FOLLOWUPS = [
    "Service was prompt and warm without feeling rushed.",
    "Pricing feels completely worth the quality and ambiance.",
    "Will definitely be coming back with friends next weekend.",
    "Packaging for delivery was spill-proof and neat.",
    "The seating was comfortable and the playlist set a relaxed mood.",
]

MIXED_OPENERS = [
    "The {dish} was quite tasty, though the rest of the {cuisine} dishes felt fairly standard.",
    "Decent experience overall—loved the {dish}, but wait times on a Saturday evening were long.",
    "Food quality is solid and the {dish} hits the spot, even if portions are slightly small for the price.",
    "Good {cuisine} flavours in {locality}; the {dish} stood out while the starters were lukewarm.",
    "Nice cozy ambiance and good {dish}, though the service slowed down once the place filled up.",
]

MIXED_FOLLOWUPS = [
    "Reasonably priced, so I wouldn't mind giving it another try on a weekday.",
    "Staff was polite despite the rush, just wish the food came out faster.",
    "Worth a visit if you stick to their signature dishes.",
    "Delivery arrived on time, though one item could have been spiced better.",
]

NEGATIVE_OPENERS = [
    "Disappointed with our visit—the {dish} tasted overly salty and lacked freshness.",
    "Expected much better {cuisine} for the price; the {dish} arrived cold and soggy.",
    "Very slow service and a cramped seating area spoiled the experience in {locality}.",
    "The {dish} was underwhelming and the order took nearly 50 minutes to reach our table.",
    "Overpriced for what you get; neither the {dish} nor the mocktails justified the bill.",
]

NEGATIVE_FOLLOWUPS = [
    "Staff seemed distracted and forgot our beverage order twice.",
    "Hard to recommend unless they tighten up kitchen consistency.",
    "Cleanliness around the tables also needed better attention.",
    "Won't be ordering from here again anytime soon.",
]


def _pick_price_range(avg_cost: int) -> int:
    if avg_cost < 500:
        return 1
    if avg_cost < 1100:
        return 2
    if avg_cost < 2000:
        return 3
    return 4


def generate_restaurants(n: int, rng: random.Random) -> list[dict]:
    """Generate `n` synthetic Zomato restaurant records."""
    city_names = list(CITIES.keys())
    city_weights = [0.22, 0.20, 0.18, 0.12, 0.10, 0.07, 0.06, 0.05]

    rows: list[dict] = []
    for idx in range(1, n + 1):
        city_canonical = rng.choices(city_names, weights=city_weights, k=1)[0]
        city_meta = CITIES[city_canonical]
        locality = rng.choice(city_meta["localities"])

        # Introduce realistic messy city variants in ~4% of rows for dbt staging to clean
        if rng.random() < 0.04:
            city_value = rng.choice(city_meta["aliases"])
        else:
            city_value = city_canonical

        num_cuisines = rng.choices([1, 2, 3], weights=[0.25, 0.50, 0.25], k=1)[0]
        chosen_cuisines = rng.sample(CUISINE_POOL, k=num_cuisines)
        cuisines_str = ", ".join(chosen_cuisines)
        if rng.random() < 0.02:
            cuisines_str = f"  {cuisines_str}  "

        tier = rng.choices(["budget", "mid", "upscale", "fine"], weights=[0.28, 0.42, 0.22, 0.08], k=1)[0]
        if tier == "budget":
            avg_cost = rng.randrange(200, 500, 50)
        elif tier == "mid":
            avg_cost = rng.randrange(500, 1100, 50)
        elif tier == "upscale":
            avg_cost = rng.randrange(1100, 2000, 100)
        else:
            avg_cost = rng.randrange(2000, 4200, 100)

        price_range = _pick_price_range(avg_cost)

        # Realistic skewed rating between 2.4 and 4.9
        base_rating = rng.gauss(3.92, 0.48)
        rating = round(max(2.3, min(4.9, base_rating)), 1)
        votes = int(max(15, min(12000, rng.lognormvariate(5.3, 1.15))))

        has_online = rng.choices(["Yes", "No"], weights=[0.78 if price_range <= 3 else 0.45, 0.22 if price_range <= 3 else 0.55], k=1)[0]
        has_booking = rng.choices(["Yes", "No"], weights=[0.65 if price_range >= 3 else 0.18, 0.35 if price_range >= 3 else 0.82], k=1)[0]

        lat = round(city_meta["lat"] + rng.uniform(-0.08, 0.08), 6)
        lon = round(city_meta["lon"] + rng.uniform(-0.08, 0.08), 6)

        prefix = rng.choice(NAME_PREFIXES)
        core = rng.choice(NAME_CORES)
        suffix = f" - {locality}" if rng.random() < 0.22 else ""
        name = f"{prefix} {core}{suffix}"
        if rng.random() < 0.02:
            name = f" {name} "

        rows.append(
            {
                "restaurant_id": f"REST_{idx:05d}",
                "name": name,
                "city": city_value,
                "locality": locality,
                "cuisines": cuisines_str,
                "avg_cost_for_two": avg_cost,
                "rating": rating,
                "votes": votes,
                "price_range": price_range,
                "has_online_delivery": has_online,
                "has_table_booking": has_booking,
                "latitude": lat,
                "longitude": lon,
                "_canonical_city": city_canonical,
                "_primary_cuisine": chosen_cuisines[0],
            }
        )
    return rows


def generate_reviews(restaurants: list[dict], total_reviews: int, rng: random.Random) -> list[dict]:
    """Generate `total_reviews` realistic customer reviews linked to `restaurants`."""
    # Guarantee every restaurant gets at least 2 reviews, distribute remainder proportionally
    n_rest = len(restaurants)
    counts = [2] * n_rest
    remaining = total_reviews - (2 * n_rest)
    if remaining < 0:
        raise ValueError("total_reviews must be at least 2x number of restaurants.")

    for _ in range(remaining):
        counts[rng.randrange(n_rest)] += 1

    end_date = date(2026, 11, 30)
    rows: list[dict] = []
    review_counter = 1

    for rest, cnt in zip(restaurants, counts):
        rest_rating = float(rest["rating"])
        primary_cuisine = rest["_primary_cuisine"]
        dishes = DISHES_BY_CUISINE.get(primary_cuisine, ["signature platter", "chef special"])
        locality = rest["locality"]

        for _ in range(cnt):
            # Sample review rating centered around restaurant's base rating
            raw_score = rng.gauss(rest_rating, 0.95)
            rev_rating = int(max(1, min(5, round(raw_score))))

            if rev_rating >= 4:
                sentiment_hint = "positive"
                opener = rng.choice(POSITIVE_OPENERS)
                followup = rng.choice(POSITIVE_FOLLOWUPS)
            elif rev_rating == 3:
                sentiment_hint = "mixed"
                opener = rng.choice(MIXED_OPENERS)
                followup = rng.choice(MIXED_FOLLOWUPS)
            else:
                sentiment_hint = "negative"
                opener = rng.choice(NEGATIVE_OPENERS)
                followup = rng.choice(NEGATIVE_FOLLOWUPS)

            dish = rng.choice(dishes)
            text = (
                opener.format(dish=dish, cuisine=primary_cuisine, locality=locality)
                + " "
                + followup
            )
            if rng.random() < 0.02:
                text = f"  {text}  "

            days_ago = rng.randint(0, 540)
            rev_date = (end_date - timedelta(days=days_ago)).isoformat()
            user_name = f"{rng.choice(USER_FIRST_NAMES)} {rng.choice(USER_LAST_INITIALS)}."

            rows.append(
                {
                    "review_id": f"REV_{review_counter:06d}",
                    "restaurant_id": rest["restaurant_id"],
                    "user_name": user_name,
                    "review_text": text,
                    "rating": rev_rating,
                    "review_date": rev_date,
                    "sentiment_hint": sentiment_hint,
                }
            )
            review_counter += 1

    return rows


def generate_dataset(
    output_dir: Path = DEFAULT_OUT_DIR,
    num_restaurants: int = 5000,
    num_reviews: int = 20000,
    seed: int = 42,
) -> tuple[Path, Path]:
    """Generate and write restaurants.csv and reviews.csv to `output_dir`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    restaurants = generate_restaurants(num_restaurants, rng)
    reviews = generate_reviews(restaurants, num_reviews, rng)

    rest_cols = [
        "restaurant_id", "name", "city", "locality", "cuisines",
        "avg_cost_for_two", "rating", "votes", "price_range",
        "has_online_delivery", "has_table_booking", "latitude", "longitude",
    ]
    rev_cols = [
        "review_id", "restaurant_id", "user_name", "review_text",
        "rating", "review_date", "sentiment_hint",
    ]

    rest_path = output_dir / "restaurants.csv"
    with rest_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rest_cols, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(restaurants)

    rev_path = output_dir / "reviews.csv"
    with rev_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rev_cols)
        writer.writeheader()
        writer.writerows(reviews)

    print(f"Generated {len(restaurants):,} restaurants -> {rest_path}")
    print(f"Generated {len(reviews):,} reviews -> {rev_path}")
    return rest_path, rev_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic Zomato datasets.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--restaurants", type=int, default=5000)
    parser.add_argument("--reviews", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    generate_dataset(
        output_dir=args.out_dir,
        num_restaurants=args.restaurants,
        num_reviews=args.reviews,
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
