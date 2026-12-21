import os
import re
import json
import ast
import sqlite3
import time
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    send_file,
    flash
)

from dotenv import load_dotenv
from google import genai
from google.genai import types

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    HRFlowable,
    PageBreak,
    KeepTogether
)


# ============================================================
# APPLICATION CONFIGURATION
# ============================================================

load_dotenv()

app = Flask(__name__)

app.secret_key = os.getenv(
    "FLASK_SECRET_KEY",
    "startup-analyzer-secret-key-change-this"
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATABASE = os.path.join(BASE_DIR, "startup_analyzer.db")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

PRIMARY_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3.8-flash"
)

BACKUP_MODEL = os.getenv(
    "GEMINI_BACKUP_MODEL",
    "gemini-3.5-flash-lite"
)

if GEMINI_API_KEY:
    client = genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=30000)
    )
else:
    client = None


# ============================================================
# DATABASE FUNCTIONS
# ============================================================

def get_db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with get_db_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                startup_name TEXT,
                startup_idea TEXT,
                industry TEXT,
                target_audience TEXT,
                budget TEXT,
                location TEXT,
                result TEXT,
                overall_score INTEGER,
                feasibility TEXT,
                created_at TEXT
            )
        """)

        connection.commit()


init_db()


def save_analysis(data, result):
    with get_db_connection() as connection:
        connection.execute("""
            INSERT INTO analyses (
                startup_name,
                startup_idea,
                industry,
                target_audience,
                budget,
                location,
                result,
                overall_score,
                feasibility,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data.get("startup_name", ""),
            data.get("startup_idea", ""),
            data.get("industry", ""),
            data.get("target_audience", ""),
            data.get("budget", ""),
            data.get("location", ""),
            json.dumps(result),
            result.get("overall_score", 0),
            result.get("feasibility", "Not Evaluated"),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))

        cursor = connection.execute("SELECT last_insert_rowid()")
        analysis_id = cursor.fetchone()[0]
        connection.commit()
        return analysis_id


def get_analysis_by_id(analysis_id):
    with get_db_connection() as connection:
        row = connection.execute(
            "SELECT * FROM analyses WHERE id = ?",
            (analysis_id,)
        ).fetchone()

    if row:
        return dict(row)

    return None


# ============================================================
# STARTUP SCORE CALCULATION
# ============================================================

def calculate_startup_score(result):
    score_fields = [
        "innovation_score",          # Problem-solution fit
        "market_demand_score",       # Industry / market potential
        "customer_demand_score",     # Target customer demand
        "execution_score",           # Location suitability
        "competition_score",
        "revenue_model_score",
        "scalability_score"
    ]

    scores = []
    for field in score_fields:
        try:
            score = int(result.get(field, 0))
            scores.append(max(0, min(100, score)))
        except (ValueError, TypeError):
            scores.append(0)

    return round(sum(scores) / len(scores)) if scores else 0


# ============================================================
# RULE-BASED FALLBACK ANALYSIS
# Used when Gemini API is unavailable
# ============================================================

def get_fallback_insights(data):
    """
    Input-aware fallback analysis.
    This is a rule-based estimate, not verified market research.
    """
    startup_name = data.get("startup_name", "Your Startup")
    startup_idea = data.get("startup_idea", "")
    industry = data.get("industry", "General")
    target_audience = data.get("target_audience", "General customers")
    budget = data.get("budget", "Not specified")
    location = data.get("location", "Not specified")

    idea_lower = startup_idea.lower()
    industry_lower = industry.lower()
    combined = f"{idea_lower} {industry_lower}"

    # Neutral starting scores; adjust only when the submitted idea contains
    # recognizable business-model signals.
    market_score = 65
    competition_score = 60
    financial_score = 60
    revenue_score = 65
    scalability_score = 65
    innovation_score = 60
    execution_score = 60

    food_delivery = any(word in combined for word in [
        "food", "restaurant", "delivery", "home chef", "homemade meal",
        "tiffin", "cloud kitchen", "foodtech", "food technology"
    ])

    if any(word in combined for word in [
        "ai", "artificial intelligence", "automation",
        "machine learning", "software", "technology"
    ]):
        innovation_score += 10
        scalability_score += 8

    if any(word in combined for word in [
        "education", "health", "healthcare", "food",
        "finance", "agriculture", "ecommerce"
    ]):
        market_score += 8

    if any(word in combined for word in [
        "subscription", "monthly", "membership", "commission", "platform"
    ]):
        revenue_score += 8

    if any(word in combined for word in [
        "small business", "local", "home-based", "low investment"
    ]):
        financial_score += 5

    if food_delivery:
        market_score += 4
        competition_score = 48
        financial_score = 55
        revenue_score = 70
        scalability_score = 68
        innovation_score = 64
        execution_score = 52

        market_explanation = (
            f"{startup_name} is targeting {target_audience} with a food ordering "
            f"and delivery concept in {location}. Demand may exist for convenient, "
            "affordable meals and trusted local food providers, but this must be "
            "tested with real customers. Run a small pilot and measure repeat orders, "
            "average order value, delivery time and customer acquisition cost."
        )
        competition_explanation = (
            "The concept will compete with established food-delivery apps such as "
            "Swiggy and Zomato, as well as local restaurants, tiffin services and "
            "direct home-chef orders. These are competitor categories to investigate; "
            "their availability and strength in the chosen launch area have not been "
            "verified. Compare menu prices, delivery fees, ratings, delivery times "
            "and customer experience."
        )
        financial_explanation = (
            f"The stated budget is {budget}. A food-delivery platform can incur costs "
            "for app or website development, restaurant and home-chef onboarding, "
            "marketing, customer support, packaging coordination and delivery "
            "operations. Start in a limited service area, track the cost per order "
            "and avoid committing the full budget before validating order volume."
        )
        revenue_explanation = (
            "Potential revenue sources include a commission on partner orders, "
            "delivery fees, optional customer subscriptions and paid promotional "
            "placements for food partners. Test whether customers accept the total "
            "checkout price and whether partner commissions leave enough margin."
        )
        scalability_explanation = (
            "Expansion should follow proven order density and repeat demand. First "
            "stabilize one small delivery zone, then add nearby zones only when "
            "delivery times, food quality, partner retention and contribution margin "
            "remain healthy."
        )
        innovation_explanation = (
            "The strongest possible differentiator is convenient access to affordable "
            "homemade meals from trusted local restaurants and home chefs. The idea "
            "will need a clear reason to choose it over existing delivery services, "
            "such as verified home-chef profiles, dependable meal plans or a focused "
            "local menu."
        )
        execution_explanation = (
            "Execution depends on reliable food partners, hygiene and quality checks, "
            "accurate menus, order handling, delivery coverage and customer support. "
            "Begin with a small manually supported pilot before investing in complex "
            "technology or expanding the delivery area."
        )

        strengths = [
            "The concept addresses a familiar need: convenient access to prepared meals.",
            "Local restaurants and home chefs can provide a varied partner network.",
            "A limited-area pilot can test the model before a larger investment."
        ]
        weaknesses = [
            "Delivery coordination and customer support can become operationally complex.",
            "Food quality, hygiene and portion consistency must be monitored across partners.",
            "The platform may face pressure from established delivery brands and discounting."
        ]
        opportunities = [
            f"Test demand among {target_audience} for affordable or homemade meal options.",
            "Build partnerships with trusted local restaurants and eligible home chefs.",
            "Explore scheduled meal plans or repeat-order offers after validating demand."
        ]
        threats = [
            "Established delivery platforms may have stronger brand awareness and logistics.",
            "Late deliveries, poor food quality or hygiene complaints can damage trust.",
            "High delivery costs, discounts or low order density may reduce margins."
        ]
        market_analysis = (
            f"Initial customer segments named for {startup_name} are {target_audience}. "
            f"The proposed launch location is {location}. Validate demand separately "
            "for each segment: students may prioritize affordability, professionals "
            "may prioritize convenience, and families may prioritize quality and "
            "reliability. These are hypotheses, not confirmed findings. Interview "
            "potential customers and run a small pilot to measure willingness to pay, "
            "preferred cuisines, order frequency and acceptable delivery fees."
        )
        competitor_analysis = (
            "Research three groups before launch: national delivery platforms "
            "(for example, Swiggy and Zomato), local restaurants that accept direct "
            "orders, and tiffin or home-chef services. For each, compare menu pricing, "
            "delivery charges, service area, meal quality, ratings, order minimums "
            "and repeat-customer offers. No live competitor or market-share data has "
            "been checked for the selected location."
        )
        recommendations = [
            "Interview at least 20 potential customers from the stated target groups.",
            "Speak with 10-15 local restaurants or home chefs and confirm their interest.",
            "Choose one small launch area and define a realistic delivery radius.",
            "Run a 2-4 week pilot using a simple website or manual order workflow.",
            "Track repeat-order rate, average order value, delivery time, complaints and cost per order.",
            "Set clear partner standards for food hygiene, packaging, menu accuracy and refunds.",
            "Calculate the contribution margin per order before spending heavily on marketing."
        ]
        executive_summary = (
            f"{startup_name} proposes a local food-ordering and delivery platform "
            f"connecting customers such as {target_audience} with restaurants and "
            f"home chefs in {location}. Its potential value is convenient access to "
            "affordable, homemade or locally prepared meals. The main challenge is "
            "building enough local order density while maintaining food quality, "
            "reliable delivery and positive unit economics. A small pilot is the "
            "recommended next step."
        )
        risk_assessment = (
            "Key risks include competition from established platforms, inconsistent "
            "food quality, hygiene and compliance obligations, delivery delays, low "
            "order density, partner churn and weak margins after discounts and delivery "
            "costs. Reduce these risks with partner checks, a limited pilot area, "
            "transparent refund rules and weekly unit-economics reviews."
        )
        business_model = (
            "A marketplace model is a reasonable starting hypothesis: onboard food "
            "partners, receive customer orders and earn a disclosed commission. "
            "Delivery fees may cover logistics, while subscriptions or promoted "
            "listings can be tested later. Finalize the model only after confirming "
            "partner willingness, customer price sensitivity and per-order costs."
        )
        conclusion = (
            f"{startup_name} has a testable local food-delivery concept, but the "
            "business should not scale based on an idea assessment alone. Validate "
            "customer demand, partner reliability, food-safety processes and "
            "contribution margin through a controlled pilot in the selected area."
        )
    else:
        market_score = min(market_score, 90)
        competition_score = min(competition_score, 90)
        financial_score = min(financial_score, 90)
        revenue_score = min(revenue_score, 90)
        scalability_score = min(scalability_score, 90)
        innovation_score = min(innovation_score, 90)
        execution_score = min(execution_score, 90)

        market_explanation = (
            f"The proposed startup operates in the {industry} industry. It should "
            f"validate customer demand among {target_audience} through surveys, "
            "interviews and a small pilot launch."
        )
        competition_explanation = (
            "Identify direct and indirect competitors. Compare their pricing, "
            "features, customer reviews and service quality before deciding how "
            "the startup will differentiate itself."
        )
        financial_explanation = (
            f"The stated budget is {budget}. Prepare a detailed cost estimate for "
            "development, marketing, operations and emergency expenses. Test the "
            "business with a limited initial spend."
        )
        revenue_explanation = (
            "Potential revenue sources may include direct sales, subscriptions, "
            "service fees, commissions or premium features. Validate willingness "
            "to pay with actual customers."
        )
        scalability_explanation = (
            "Growth may be possible by improving the product, standardizing "
            "operations and entering new customer segments after the initial "
            "business model is proven."
        )
        innovation_explanation = (
            "Clearly explain what makes the solution different from existing "
            "alternatives and why customers would choose it."
        )
        execution_explanation = (
            "Execution will depend on a capable team, realistic milestones, "
            "customer feedback and consistent monitoring of costs and results."
        )
        strengths = [
            "The idea addresses a business opportunity that can be tested.",
            "A small pilot can help validate the concept before scaling.",
            "Customer feedback can guide product and service improvements."
        ]
        weaknesses = [
            "The business may need more detailed market validation.",
            "Initial customer acquisition may require time and investment.",
            "The revenue model needs to be tested before scaling."
        ]
        opportunities = [
            f"Potential to reach more customers in the {industry} industry.",
            "Opportunity to build partnerships with relevant businesses.",
            "Potential to expand services based on customer requirements."
        ]
        threats = [
            "Existing competitors may already have established customers.",
            "Changes in customer preferences may affect demand.",
            "Unexpected operating costs may affect profitability."
        ]
        market_analysis = (
            f"The proposed business targets {target_audience} in {location}. "
            "Study customer demand, pricing expectations, market size and current "
            "alternatives through interviews and a small pilot. No live market data "
            "has been verified by this fallback analysis."
        )
        competitor_analysis = (
            "Research at least three direct or indirect alternatives. Compare "
            "their pricing, features, customer reviews, strengths and weaknesses. "
            "No live competitor data has been verified by this fallback analysis."
        )
        recommendations = [
            "Conduct customer interviews and validate the problem.",
            "Research at least three major competitors.",
            "Build a minimum viable product (MVP).",
            "Test the product with a small group of real customers.",
            "Prepare a monthly budget and cash-flow estimate.",
            "Improve the business model using customer feedback."
        ]
        executive_summary = (
            f"{startup_name} is a proposed business concept in the {industry} "
            f"industry for {target_audience}. The idea should be validated through "
            "market research, customer feedback and a practical pilot before making "
            "a large financial commitment."
        )
        risk_assessment = (
            "Key risks include uncertain customer demand, competition, financial "
            "pressure and execution challenges. Reduce these through research, "
            "controlled spending and gradual growth."
        )
        business_model = (
            "A suitable business model should be selected after validating "
            "customer willingness to pay. Possible options include direct sales, "
            "subscriptions, commissions or service-based revenue."
        )
        conclusion = (
            "The concept has areas worth exploring, but its success will depend "
            "on market validation, financial planning and execution."
        )

    return {
        "market_demand_score": min(90, market_score),
        "customer_demand_score": min(90, max(45, market_score - 3)),
       "customer_demand_explanation": (
    (
        f"Demand from {target_audience} is a hypothesis to validate, not a confirmed market fact. "
        "Check their preferred meal options, acceptable prices, purchase frequency and willingness "
        "to switch from existing services. Use interviews, pre-orders and a short pilot to measure "
        "actual conversion and repeat purchases."
    )
    if food_delivery else
    (
        f"Demand among {target_audience} is not yet confirmed. Conduct customer interviews, "
        "surveys and a small pilot to understand their needs, willingness to pay, purchase "
        "frequency and expectations. Use actual feedback and customer response to validate "
        "whether sufficient demand exists."
    )
),
        "competition_score": min(90, competition_score),
        "financial_feasibility_score": min(90, financial_score),
        "revenue_model_score": min(90, revenue_score),
        "scalability_score": min(90, scalability_score),
        "innovation_score": min(90, innovation_score),
        "execution_score": min(90, execution_score),
        "market_demand_explanation": market_explanation,
        "competition_explanation": competition_explanation,
        "financial_feasibility_explanation": financial_explanation,
        "revenue_model_explanation": revenue_explanation,
        "scalability_explanation": scalability_explanation,
        "innovation_explanation": innovation_explanation,
        "execution_explanation": execution_explanation,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "opportunities": opportunities,
        "threats": threats,
        "market_analysis": market_analysis,
        "competitor_analysis": competitor_analysis,
        "recommendations": recommendations,
        "executive_summary": executive_summary,
        "risk_assessment": risk_assessment,
        "business_model": business_model,
        "conclusion": conclusion
    }


# ============================================================
# GEMINI AI ANALYSIS
# ============================================================


def generate_ai_insights(data):

    if client is None:
        raise Exception("Gemini API key not found.")

    prompt = f"""
You are an experienced startup business analyst.

Analyze the startup realistically. Do not invent market statistics.
IMPORTANT SCORING RULE:
- Every score must be an integer from 0 to 100.
- Never use a 0-10 scoring scale.
- 50 means average, 70 means good, 90 means excellent.
- Evaluate every dimension realistically using the startup idea,
  budget, target customers and location.
- Return scores in the exact 0-100 range.
Return valid JSON only, without Markdown.

Startup Name: {data.get("startup_name", "")}
Startup Idea: {data.get("startup_idea", "")}
Industry: {data.get("industry", "")}
Target Audience: {data.get("target_audience", "")}
Budget: {data.get("budget", "")}
Location: {data.get("location", "")}

Return this exact JSON structure:

{{
    "market_demand_score": 0,
    "customer_demand_score": 0,
    "competition_score": 0,
    "financial_feasibility_score": 0,
    "revenue_model_score": 0,
    "scalability_score": 0,
    "innovation_score": 0,
    "execution_score": 0,
    "market_demand_explanation": "",
    "customer_demand_explanation": "",
    "competition_explanation": "",
    "financial_feasibility_explanation": "",
    "revenue_model_explanation": "",
    "scalability_explanation": "",
    "innovation_explanation": "",
    "execution_explanation": "",
    "executive_summary": "",
    "risk_assessment": "",
    "business_model": "",
    "market_analysis": "",
    "competitor_analysis": "",
    "conclusion": "",
    "strengths": [],
    "weaknesses": [],
    "opportunities": [],
    "threats": [],
    "recommendations": []
}}
"""

    models_to_try = list(dict.fromkeys([
        PRIMARY_MODEL,
        BACKUP_MODEL
    ]))

    errors = []

    for model_name in models_to_try:
        try:
            print(f"Trying Gemini model: {model_name}")

            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.3,
                    response_mime_type="application/json",
                    max_output_tokens=3000
                )
            )

            response_text = (response.text or "").strip()

            if response_text.startswith("```"):
                response_text = response_text.replace(
                    "```json", ""
                ).replace("```", "").strip()

            result = json.loads(response_text)

            required_scores = [
                "market_demand_score",
                "customer_demand_score",
                "competition_score",
                "financial_feasibility_score",
                "revenue_model_score",
                "scalability_score",
                "innovation_score",
                "execution_score"
            ]

            raw_scores = []
            for field in required_scores:
                try:
                    score = float(result.get(field, 60))
                except (ValueError, TypeError):
                    score = 60

                raw_scores.append(score)

            if raw_scores and max(raw_scores) <= 10:
                raw_scores = [score * 10 for score in raw_scores]

            for field, score in zip(required_scores, raw_scores):
                result[field] = max(0, min(100, round(score)))

            required_text_fields = [           
                "market_demand_explanation",
                "customer_demand_explanation",
                "competition_explanation",
                "financial_feasibility_explanation",
                "revenue_model_explanation",
                "scalability_explanation",
                "innovation_explanation",
                "execution_explanation",
                "executive_summary",
                "risk_assessment",
                "business_model",
                "market_analysis",
                "competitor_analysis",
                "conclusion"
            ]

            for field in required_text_fields:
                result[field] = str(result.get(field, ""))

            required_list_fields = [
                "strengths",
                "weaknesses",
                "opportunities",
                "threats",
                "recommendations"
            ]

            for field in required_list_fields:
                value = result.get(field, [])

                if not isinstance(value, list):
                    value = [value] if value else []

                result[field] = [str(item) for item in value]

            result["ai_model"] = model_name
            result["analysis_type"] = "Gemini AI Analysis"

            print(f"Gemini analysis successful using: {model_name}")

            return result

        except Exception as error:
            print(f"Model {model_name} failed: {repr(error)}")
            errors.append(f"{model_name}: {error}")

    raise Exception(
        "All Gemini models failed. " + " | ".join(errors)
    )



# ============================================================
# COMPLETE STARTUP ANALYSIS
# ============================================================

def analyze_startup(data):

    try:
        result = generate_ai_insights(data)

    except Exception as error:
        print("Gemini analysis error:", error)

        result = get_fallback_insights(data)

        result["ai_model"] = "Rule-Based Fallback"
        result["analysis_type"] = "Fallback Analysis"
        result["ai_error"] = str(error)

    overall_score = calculate_startup_score(result)

    if overall_score >= 75:
        feasibility = "High Potential"
    elif overall_score >= 50:
        feasibility = "Moderate Potential"
    else:
        feasibility = "Needs Improvement"

    result["overall_score"] = overall_score
    result["feasibility"] = feasibility
    result["generated_at"] = datetime.now().strftime(
        "%d %B %Y, %I:%M %p"
    )

    result["startup_name"] = data.get("startup_name", "")
    result["startup_idea"] = data.get("startup_idea", "")
    result["idea"] = data.get("startup_idea", "")
    result["industry"] = data.get("industry", "")
    result["target_audience"] = data.get("target_audience", "")
    result["customers"] = data.get("target_audience", "")
    result["budget"] = data.get("budget", "")
    result["location"] = data.get("location", "")

    # Normalize legacy scoring fields for the current result.html template.
    result["problem_score"] = int(result.get("innovation_score", 60) or 0)
    result["industry_score"] = int(result.get("market_demand_score", 65) or 0)
    result["customer_score"] = int(result.get("customer_demand_score", max(45, int(result.get("market_demand_score", 65) or 65) - 3)) or 0)
    result["location_score"] = int(result.get("execution_score", 60) or 0)
    result["competition_score"] = int(result.get("competition_score", 60) or 0)
    result["revenue_model_score"] = int(result.get("revenue_model_score", 65) or 0)
    result["scalability_score"] = int(result.get("scalability_score", 65) or 0)

    explanation_defaults = {
        "innovation_explanation": "Evaluate how clearly the startup solves a specific customer problem and what makes its solution different.",
        "market_demand_explanation": "Validate market demand through customer interviews, surveys and a small pilot.",
        "customer_demand_explanation": "Check customer needs, willingness to pay, purchase frequency and repeat demand.",
        "execution_explanation": "Evaluate operational requirements, resources, location suitability and execution challenges.",
        "competition_explanation": "Identify direct and indirect competitors. Compare their pricing, features, customer reviews and service quality to determine how the startup can differentiate itself.",
        "revenue_model_explanation": "Evaluate potential revenue sources and validate customer willingness to pay.",
        "scalability_explanation": "Assess whether the business can expand sustainably while maintaining quality and profitability."
    }

    for key, default_text in explanation_defaults.items():
        if not str(result.get(key, "")).strip():
            result[key] = default_text
            
    result["score_explanations"] = {
        "problem": result.get("innovation_explanation", "Assess how clearly the solution addresses the customer problem."),
        "industry": result.get("market_demand_explanation", "Validate the opportunity in the selected industry."),
        "customers": result.get("customer_demand_explanation", "Validate willingness to pay, purchase frequency, preferred options and repeat demand with the intended customers."),
        "location": result.get("execution_explanation", "Evaluate local operations, access and delivery feasibility."),
        "competition": result.get("competition_explanation", "Compare direct and indirect competitors."),
        "revenue_model": result.get("revenue_model_explanation", "Test customer willingness to pay and revenue sources."),
        "scalability": result.get("scalability_explanation") or "Evaluate the startup's potential to expand into new customer segments and locations while maintaining operational efficiency, product quality and profitability."
    }
   
    # ========================================================
    # SMART BUDGET ALLOCATION
    # Supports Agriculture, E-commerce, Food and Other Startups
    # ========================================================

    idea_and_industry = (
        str(data.get("startup_idea", "")) + " " +
        str(data.get("industry", ""))
    ).lower()

    budget_digits = re.sub(
        r"[^0-9]", "", str(data.get("budget", ""))
    )

    try:
        budget_amount = int(budget_digits) if budget_digits else 0
    except (ValueError, TypeError):
        budget_amount = 0

    result["budget_plan"] = []

    is_agriculture = any(term in idea_and_industry for term in [
        "agriculture", "farmer", "farmers", "farming",
        "vegetable", "vegetables", "fruits", "produce",
        "grocery", "farm-to-fork", "farm to fork"
    ])

    is_food_business = any(term in idea_and_industry for term in [
        "food", "restaurant", "delivery", "tiffin",
        "home chef", "homemade meal", "food technology",
        "foodtech"
    ])

    if budget_amount > 0:

        if is_agriculture:

            allocations = [
                ("Farmer Procurement and Payments", 25),
                ("Storage and Cold Chain Facilities", 20),
                ("Delivery and Transportation", 20),
                ("Technology and Website Development", 10),
                ("Marketing and Customer Acquisition", 10),
                ("Packaging and Quality Control", 5),
                ("Compliance and Administration", 3),
                ("Emergency / Contingency Reserve", 7)
            ]

        elif is_food_business:

            allocations = [
                ("Technology / Website / Ordering System", 20),
                ("Delivery and Daily Operations", 25),
                ("Partner Onboarding and Quality Checks", 15),
                ("Marketing and Customer Acquisition", 15),
                ("Packaging and Administration", 10),
                ("Compliance and Food Safety", 5),
                ("Contingency Reserve", 10)
            ]

        else:

            allocations = [
                ("Product / Technology Development", 20),
                ("Operations and Infrastructure", 20),
                ("Marketing and Customer Acquisition", 20),
                ("Team and Human Resources", 15),
                ("Sales and Business Development", 10),
                ("Legal and Administration", 5),
                ("Contingency Reserve", 10)
            ]

        for label, percentage in allocations:

            result["budget_plan"].append({
                "category": label,
                "percentage": percentage,
                "amount": round(
                    budget_amount * percentage / 100
                )
            })

        result["budget_plan_note"] = (
            "This is an indicative budget allocation generated "
            "for initial business planning. Actual expenses may "
            "vary depending on local quotations, operational "
            "requirements and business conditions."
        )

    else:

        result["budget_plan_note"] = (
            "Enter a numeric estimated budget to generate "
            "an indicative budget allocation."
        )

    for key in ("market_analysis", "competitor_analysis"):
        value = result.get(key, "")
        if isinstance(value, str):
            result[key] = [value] if value.strip() else []
        elif not isinstance(value, list):
            result[key] = [str(value)] if value else []
    # Fix unnecessary article before startup name in generated text.
    startup_name = str(result.get("startup_name", "")).strip()

    if startup_name:
        generated_text_fields = [
            "executive_summary",
            "business_model",
            "risk_assessment",
            "market_analysis",
            "competitor_analysis",
            "conclusion"
        ]

        for field in generated_text_fields:
            value = result.get(field)

            if isinstance(value, str):
                result[field] = re.sub(
                    rf"\b(?:a|an)\s+{re.escape(startup_name)}\s+is\b",
                    f"{startup_name} is",
                    value,
                    flags=re.IGNORECASE
                )
    return result


# ============================================================
# PART 1 ENDS HERE
# PART 2 WILL START WITH PDF GENERATION
# ============================================================

# ============================================================
# PDF GENERATION - PAGINATION / OVERLAP FIXES
# ============================================================

PDF_NAVY = colors.HexColor("#142B3B")
PDF_TEAL = colors.HexColor("#0F766E")
PDF_IVORY = colors.HexColor("#F7F5EF")
PDF_LIGHT_TEAL = colors.HexColor("#D8ECE8")
PDF_LIGHT_GREY = colors.HexColor("#F1F4F5")
PDF_DARK = colors.HexColor("#263746")
PDF_GREY = colors.HexColor("#657580")
PDF_WHITE = colors.white


def safe_text(value):
    """Safely convert values into ReportLab Paragraph text."""
    if value is None:
        return ""

    return escape(str(value)).replace("\n", "<br/>")


def make_paragraph(text, style):
    return Paragraph(safe_text(text), style)


def make_bullet_list(items, style):
    if not isinstance(items, list):
        items = [str(items)]

    elements = []

    for item in items:
        elements.append(
            Paragraph(
                "&#8226; " + safe_text(item),
                style
            )
        )
        elements.append(Spacer(1, 5))

    if not elements:
        elements.append(
            Paragraph("No information available.", style)
        )

    return elements


def add_page_header_footer(canvas, document):
    canvas.saveState()

    page_width, page_height = A4

    # Header background line
    canvas.setStrokeColor(PDF_TEAL)
    canvas.setLineWidth(2)
    canvas.line(
        42,
        page_height - 34,
        page_width - 42,
        page_height - 34
    )

    # Header title
    canvas.setFont("Helvetica-Bold", 9)
    canvas.setFillColor(PDF_NAVY)
    canvas.drawString(
        42,
        page_height - 27,
        "STARTUP ANALYZER AI"
    )

    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(PDF_GREY)
    canvas.drawRightString(
        page_width - 42,
        page_height - 27,
        "CONFIDENTIAL BUSINESS ANALYSIS"
    )

    # Footer
    canvas.setStrokeColor(colors.HexColor("#D9E0E3"))
    canvas.setLineWidth(0.6)
    canvas.line(
        42,
        35,
        page_width - 42,
        35
    )

    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(PDF_GREY)

    canvas.drawString(
        42,
        22,
        "Generated by Startup Analyzer AI"
    )

    canvas.drawRightString(
        page_width - 42,
        22,
        f"Page {document.page}"
    )

    canvas.restoreState()



def generate_pdf(result):

    buffer = BytesIO()

    # --------------------------------------------------------
    # PROFESSIONAL PDF THEME
    # --------------------------------------------------------

    NAVY = colors.HexColor("#142B3B")
    TEAL = colors.HexColor("#0F766E")
    IVORY = colors.HexColor("#F7F5EF")
    LIGHT_TEAL = colors.HexColor("#E3F1EE")
    LIGHT_GREY = colors.HexColor("#F1F4F5")
    DARK = colors.HexColor("#263746")
    GREY = colors.HexColor("#657580")
    BORDER = colors.HexColor("#DCE5E5")
    WHITE = colors.white
    GOLD = colors.HexColor("#D6A84B")

    # --------------------------------------------------------
    # FONT CONFIGURATION
    # --------------------------------------------------------

    project_dir = os.path.dirname(os.path.abspath(__file__))
    fonts_dir = os.path.join(project_dir, "fonts")
    windows_fonts = os.path.join(
        os.environ.get("WINDIR", r"C:\Windows"), "Fonts"
    )

    def register_font(name, paths):
        for path in paths:
            if os.path.isfile(path):
                try:
                    pdfmetrics.registerFont(TTFont(name, path))
                    return True
                except Exception:
                    pass
        return False

    register_font("StartupRegular", [
        os.path.join(fonts_dir, "DejaVuSans.ttf"),
        os.path.join(fonts_dir, "Inter-Regular.ttf"),
        os.path.join(windows_fonts, "segoeui.ttf")
    ])

    register_font("StartupBold", [
        os.path.join(fonts_dir, "DejaVuSans-Bold.ttf"),
        os.path.join(fonts_dir, "Inter-Bold.ttf"),
        os.path.join(windows_fonts, "segoeuib.ttf")
    ])
    FONT = (
        "StartupRegular"
        if "StartupRegular" in pdfmetrics.getRegisteredFontNames()
        else "Helvetica"
    )

    BOLD = (
        "StartupBold"
        if "StartupBold" in pdfmetrics.getRegisteredFontNames()
        else "Helvetica-Bold"
    )

    try:
        pdfmetrics.registerFontFamily(
            "StartupRegular",
            normal="StartupRegular",
            bold="StartupBold",
            italic="StartupRegular",
            boldItalic="StartupBold"
        )
    except Exception:
        pass

    # --------------------------------------------------------
    # DOCUMENT
    # --------------------------------------------------------

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=42,
        leftMargin=42,
        topMargin=57,
        bottomMargin=48,
        title="Startup Analysis Report",
        author="Startup Analyzer AI",
        subject="Startup Feasibility and Business Analysis"
    )

    styles = getSampleStyleSheet()

    styles.add(ParagraphStyle(
        name="CoverEyebrow",
        fontName=BOLD,
        fontSize=9,
        leading=13,
        textColor=TEAL,
        spaceAfter=10
    ))

    styles.add(ParagraphStyle(
        name="CoverTitle",
        fontName=BOLD,
        fontSize=27,
        leading=33,
        textColor=NAVY,
        spaceAfter=9
    ))

    styles.add(ParagraphStyle(
        name="CoverSubtitle",
        fontName=FONT,
        fontSize=10,
        leading=16,
        textColor=GREY,
        spaceAfter=18
    ))

    styles.add(ParagraphStyle(
        name="SectionTitle",
        fontName=BOLD,
        fontSize=17,
        leading=22,
        textColor=NAVY,
        spaceBefore=8,
        spaceAfter=9,
        keepWithNext=True
    ))

    styles.add(ParagraphStyle(
        name="SubTitle",
        fontName=BOLD,
        fontSize=10,
        leading=14,
        textColor=TEAL,
        spaceBefore=7,
        spaceAfter=5,
        keepWithNext=True
    ))

    styles.add(ParagraphStyle(
        name="BodyTextCustom",
        fontName=FONT,
        fontSize=9,
        leading=14,
        textColor=DARK,
        spaceAfter=6,
        splitLongWords=1
    ))

    styles.add(ParagraphStyle(
        name="SmallTextCustom",
        fontName=FONT,
        fontSize=7.5,
        leading=11,
        textColor=GREY
    ))

    styles.add(ParagraphStyle(
        name="LabelCustom",
        fontName=BOLD,
        fontSize=7.5,
        leading=10,
        textColor=GREY
    ))

    styles.add(ParagraphStyle(
        name="ValueCustom",
        fontName=BOLD,
        fontSize=9,
        leading=13,
        textColor=NAVY
    ))

    styles.add(ParagraphStyle(
        name="ScoreNumber",
        fontName=BOLD,
        fontSize=19,
        leading=23,
        alignment=TA_CENTER,
        textColor=TEAL
    ))

    styles.add(ParagraphStyle(
        name="ScoreLabel",
        fontName=BOLD,
        fontSize=8,
        leading=11,
        alignment=TA_CENTER,
        textColor=NAVY
    ))

    styles.add(ParagraphStyle(
        name="CardHeading",
        fontName=BOLD,
        fontSize=10,
        leading=13,
        textColor=NAVY
    ))

    styles.add(ParagraphStyle(
        name="WhiteHeader",
        fontName=BOLD,
        fontSize=8,
        leading=11,
        textColor=WHITE
    ))

    def P(value, style="BodyTextCustom"):
        if value is None:
            value = ""
        return Paragraph(
            escape(str(value)).replace("\n", "<br/>"),
            styles[style]
        )

    def section(title):
        return [
            Spacer(1, 8),
            P(title, "SectionTitle"),
            HRFlowable(
                width="100%",
                thickness=1.2,
                color=TEAL,
                spaceBefore=0,
                spaceAfter=10
            )
        ]

    def bullets(items):
        if not isinstance(items, list):
            items = [items] if items else []

        output = []

        for item in items:
            output.append(
                Paragraph(
                    "&#8226;&nbsp;&nbsp;" +
                    escape(str(item)),
                    styles["BodyTextCustom"]
                )
            )

        if not output:
            output.append(P("No information available."))

        return output

    def format_amount(value):
        try:
            return "₹" + format(int(float(value)), ",")
        except (ValueError, TypeError):
            return "₹" + str(value)

    # --------------------------------------------------------
    # HEADER AND FOOTER
    # --------------------------------------------------------

    def draw_page(canvas, doc):
        canvas.saveState()

        page_width, page_height = A4

        canvas.setFillColor(NAVY)
        canvas.rect(
            0,
            page_height - 43,
            page_width,
            43,
            fill=1,
            stroke=0
        )

        canvas.setFillColor(WHITE)
        canvas.setFont(BOLD, 9)
        canvas.drawString(
            42,
            page_height - 26,
            "STARTUP ANALYZER AI"
        )

        canvas.setFont(FONT, 7.5)
        canvas.setFillColor(colors.HexColor("#D6E5E5"))
        canvas.drawRightString(
            page_width - 42,
            page_height - 26,
            "STARTUP FEASIBILITY REPORT"
        )

        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.6)
        canvas.line(42, 35, page_width - 42, 35)

        canvas.setFillColor(GREY)
        canvas.setFont(FONT, 7.5)
        canvas.drawString(
            42,
            22,
            "Generated by Startup Analyzer AI"
        )

        canvas.drawRightString(
            page_width - 42,
            22,
            f"Page {doc.page}"
        )

        canvas.restoreState()

    # --------------------------------------------------------
    # REPORT DATA
    # --------------------------------------------------------

    startup_name = result.get("startup_name") or "Your Startup"
    startup_idea = result.get(
        "startup_idea",
        result.get("idea", "Not provided.")
    )

    industry = result.get("industry") or "Not specified"
    audience = result.get(
        "target_audience",
        result.get("customers", "Not specified")
    )
    location = result.get("location") or "Not specified"
    budget = result.get("budget") or "Not specified"

    overall_score = result.get("overall_score", 0)
    feasibility = result.get("feasibility", "Not Evaluated")
    generated_at = result.get("generated_at", "")

    story = []

    # ========================================================
    # PAGE 1 - STARTUP OVERVIEW
    # ========================================================

    story.append(Spacer(1, 12))

    story.append(P("BUSINESS IDEA EVALUATION  /  2026", "CoverEyebrow"))

    story.append(P("Startup Overview", "CoverTitle"))

    story.append(P(
        "A structured overview of your business concept, "
        "target market and initial opportunity.",
        "CoverSubtitle"
    ))

    # Startup name highlight card

    name_card = Table(
        [[
            P("STARTUP NAME", "LabelCustom"),
            P(startup_name, "ValueCustom")
        ]],
        colWidths=[document.width * 0.28, document.width * 0.72]
    )

    name_card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_TEAL),
        ("BOX", (0, 0), (-1, -1), 0.8, TEAL),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 13),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 13)
    ]))

    story.append(name_card)
    story.append(Spacer(1, 16))

    story.extend(section("Startup Details"))

    details = [
        ("Industry", industry),
        ("Target Customers", audience),
        ("Location", location),
        ("Estimated Budget", budget),
        ("Report Generated", generated_at or "Not available")
    ]

    detail_data = []

    for label, value in details:
        detail_data.append([
            P(label, "LabelCustom"),
            P(value, "ValueCustom")
        ])

    details_table = Table(
        detail_data,
        colWidths=[
            document.width * 0.30,
            document.width * 0.70
        ]
    )

    details_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), IVORY),
        ("BOX", (0, 0), (-1, -1), 0.7, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10)
    ]))

    story.append(details_table)

    story.extend(section("About the Startup Idea"))

    idea_box = Table(
        [[P(startup_idea)]],
        colWidths=[document.width]
    )

    idea_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_GREY),
        ("BOX", (0, 0), (-1, -1), 0.7, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 13),
        ("RIGHTPADDING", (0, 0), (-1, -1), 13),
        ("TOPPADDING", (0, 0), (-1, -1), 13),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 13),
        ("VALIGN", (0, 0), (-1, -1), "TOP")
    ]))

    story.append(idea_box)

    story.extend(section("Executive Summary"))

    story.append(P(
        result.get(
            "executive_summary",
            "No executive summary available."
        )
    ))

    story.append(Spacer(1, 8))

    story.append(P(
        "This overview presents the information submitted for the startup "
        "assessment. Business assumptions should be validated with real "
        "customers before investment decisions.",
        "SmallTextCustom"
    ))

    # ========================================================
    # PAGE 2 - FEASIBILITY ANALYSIS
    # ========================================================

    story.append(PageBreak())

    story.append(P("BUSINESS EVALUATION  /  01", "CoverEyebrow"))
    story.append(P("Feasibility Analysis", "CoverTitle"))

    story.append(P(
        "Evaluation of the startup across seven important business dimensions.",
        "CoverSubtitle"
    ))

    score_fields = [
        ("Problem-Solution Fit", "problem_score"),
        ("Industry / Market Potential", "industry_score"),
        ("Target Customer Demand", "customer_score"),
        ("Location Suitability", "location_score"),
        ("Competition", "competition_score"),
        ("Revenue Model", "revenue_model_score"),
        ("Scalability", "scalability_score")
    ]

    explanations = result.get("score_explanations", {})

    if not isinstance(explanations, dict):
        explanations = {}

    explanation_keys = [
        ("Problem-Solution Fit", "problem"),
        ("Industry / Market Potential", "industry"),
        ("Target Customer Demand", "customers"),
        ("Location Suitability", "location"),
        ("Competition", "competition"),
        ("Revenue Model", "revenue_model"),
        ("Scalability", "scalability")
    ]

    # Score cards in a two-column grid

    score_cards = []

    for label, field in score_fields:
        try:
            score = max(0, min(100, int(result.get(field, 0))))
        except (ValueError, TypeError):
            score = 0

        card = Table(
            [[
                P(f"{score}/100", "ScoreNumber")
            ], [
                P(label, "ScoreLabel")
            ]],
            colWidths=[document.width * 0.47]
        )

        card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), LIGHT_TEAL),
            ("BOX", (0, 0), (-1, -1), 0.8, BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 9),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE")
        ]))

        score_cards.append(card)

    card_rows = []

    for i in range(0, len(score_cards), 2):
        right_card = (
            score_cards[i + 1]
            if i + 1 < len(score_cards)
            else ""
        )
        card_rows.append([score_cards[i], right_card])

    cards_table = Table(
        card_rows,
        colWidths=[
            document.width * 0.50,
            document.width * 0.50
        ],
        hAlign="LEFT"
    )

    cards_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4)
    ]))

    story.append(cards_table)
    story.append(Spacer(1, 12))

    # Overall feasibility card

    overall_card = Table(
        [[
            P(f"{overall_score}/100", "ScoreNumber"),
            [
                P("OVERALL FEASIBILITY", "LabelCustom"),
                P(feasibility, "CardHeading"),
                P(
                    "Average score across the seven evaluation dimensions.",
                    "SmallTextCustom"
                )
            ]
        ]],
        colWidths=[
            document.width * 0.34,
            document.width * 0.66
        ]
    )

    overall_card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), IVORY),
        ("BOX", (0, 0), (-1, -1), 1, TEAL),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12)
    ]))

    story.append(overall_card)

    story.extend(section("Detailed Score Explanations"))

    for label, key in explanation_keys:
        story.append(P(label, "SubTitle"))
        story.append(P(
            explanations.get(key, "No explanation available.")
        ))

    # ========================================================
    # PAGE 3 - BUSINESS AND MARKET ANALYSIS
    # ========================================================

    story.append(PageBreak())

    story.append(P("BUSINESS STRATEGY  /  02", "CoverEyebrow"))
    story.append(P("Business & Market Analysis", "CoverTitle"))

    story.append(P(
        "Understanding the business model, market opportunity "
        "and competitive environment.",
        "CoverSubtitle"
    ))

    story.extend(section("Business Model"))
    story.append(P(
        result.get("business_model", "No business model available.")
    ))

    story.extend(section("Market Analysis"))

    market_analysis = result.get("market_analysis", [])

    if isinstance(market_analysis, list):
        story.extend(bullets(market_analysis))
    else:
        story.append(P(market_analysis or "No market analysis available."))

    story.extend(section("Competitor Analysis"))

    competitor_analysis = result.get("competitor_analysis", [])

    if isinstance(competitor_analysis, list):
        story.extend(bullets(competitor_analysis))
    else:
        story.append(P(
            competitor_analysis or "No competitor analysis available."
        ))

    # ========================================================
    # PAGE 4 - SWOT ANALYSIS
    # ========================================================

    story.append(PageBreak())

    story.append(P("STRATEGIC REVIEW  /  03", "CoverEyebrow"))
    story.append(P("SWOT Analysis", "CoverTitle"))

    story.append(P(
        "A structured view of internal strengths and weaknesses "
        "along with external opportunities and threats.",
        "CoverSubtitle"
    ))

    swot_items = [
        ("Strengths", "strengths", LIGHT_TEAL),
        ("Weaknesses", "weaknesses", LIGHT_GREY),
        ("Opportunities", "opportunities", IVORY),
        ("Threats", "threats", LIGHT_GREY)
    ]

    for heading, key, background in swot_items:

        items = result.get(key, [])

        if not isinstance(items, list):
            items = [items] if items else []

        content = [P(heading, "CardHeading")]
        content.append(Spacer(1, 5))

        for item in items:
            content.append(
                Paragraph(
                    "&#8226;&nbsp;&nbsp;" + escape(str(item)),
                    styles["BodyTextCustom"]
                )
            )

        if not items:
            content.append(P("No information available."))

        swot_card = Table(
            [[content]],
            colWidths=[document.width]
        )

        swot_card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), background),
            ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 13),
            ("RIGHTPADDING", (0, 0), (-1, -1), 13),
            ("TOPPADDING", (0, 0), (-1, -1), 11),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("VALIGN", (0, 0), (-1, -1), "TOP")
        ]))

        story.append(swot_card)
        story.append(Spacer(1, 12))

    # ========================================================
    # PAGE 5 - BUDGET AND RISK ASSESSMENT
    # ========================================================

    story.append(PageBreak())

    story.append(P("FINANCIAL REVIEW  /  04", "CoverEyebrow"))
    story.append(P("Budget & Risk Assessment", "CoverTitle"))

    story.append(P(
        "Indicative financial planning and important risks "
        "to consider before launching.",
        "CoverSubtitle"
    ))

    story.extend(section("Estimated Budget Allocation"))

    budget_plan = result.get("budget_plan", [])

    if budget_plan:

        budget_data = [[
            P("Budget Category", "WhiteHeader"),
            P("Share", "WhiteHeader"),
            P("Estimated Amount", "WhiteHeader")
        ]]

        for item in budget_plan:
            budget_data.append([
                P(item.get("category", "")),
                P(str(item.get("percentage", 0)) + "%"),
                P(format_amount(item.get("amount", 0)))
            ])

        budget_table = Table(
            budget_data,
            colWidths=[
                document.width * 0.53,
                document.width * 0.17,
                document.width * 0.30
            ],
            repeatRows=1
        )

        budget_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, IVORY]),
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 1), (-1, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 9),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 9)
        ]))

        story.append(budget_table)

    else:
        story.append(P(
            "No budget allocation is available for this analysis."
        ))

    story.append(Spacer(1, 7))
    story.append(P(
        result.get("budget_plan_note", ""),
        "SmallTextCustom"
    ))

    story.extend(section("Risk Assessment"))

    story.append(P(
        result.get("risk_assessment", "No risk assessment available.")
    ))

    # ========================================================
    # PAGE 6 - RECOMMENDATIONS AND CONCLUSION
    # ========================================================

    story.append(PageBreak())

    story.append(P("ACTION PLAN  /  05", "CoverEyebrow"))
    story.append(P("Recommendations & Conclusion", "CoverTitle"))

    story.append(P(
        "Practical next steps for validating and improving the startup idea.",
        "CoverSubtitle"
    ))

    story.extend(section("Recommendations"))

    recommendations = result.get("recommendations", [])

    if not isinstance(recommendations, list):
        recommendations = [recommendations] if recommendations else []

    for index, item in enumerate(recommendations, start=1):

        recommendation_card = Table(
            [[
                P(str(index).zfill(2), "ScoreNumber"),
                P(item, "BodyTextCustom")
            ]],
            colWidths=[
                document.width * 0.13,
                document.width * 0.87
            ]
        )

        recommendation_card.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), LIGHT_GREY),
            ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8)
        ]))

        story.append(recommendation_card)
        story.append(Spacer(1, 7))

    story.extend(section("Final Conclusion"))

    conclusion_box = Table(
        [[P(
            result.get(
                "conclusion",
                "No conclusion available."
            )
        )]],
        colWidths=[document.width]
    )

    conclusion_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_TEAL),
        ("BOX", (0, 0), (-1, -1), 0.8, TEAL),
        ("LEFTPADDING", (0, 0), (-1, -1), 13),
        ("RIGHTPADDING", (0, 0), (-1, -1), 13),
        ("TOPPADDING", (0, 0), (-1, -1), 13),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 13),
        ("VALIGN", (0, 0), (-1, -1), "TOP")
    ]))

    story.append(conclusion_box)

    story.extend(section("Important Note"))

    story.append(P(
        "This report contains AI-generated or rule-based preliminary "
        "assessments. Scores are indicative and do not guarantee business "
        "success. Market demand, competitor information, pricing, costs "
        "and legal requirements must be independently verified before "
        "making financial or business decisions."
    ))

    story.append(Spacer(1, 12))

    story.append(HRFlowable(
        width="100%",
        thickness=1.2,
        color=TEAL,
        spaceBefore=5,
        spaceAfter=9
    ))

    story.append(P(
        "STARTUP ANALYZER AI  |  BUSINESS FEASIBILITY REPORT",
        "SmallTextCustom"
    ))

    # --------------------------------------------------------
    # BUILD PDF
    # --------------------------------------------------------

    document.build(
        story,
        onFirstPage=draw_page,
        onLaterPages=draw_page
    )

    buffer.seek(0)
    return buffer



# ============================================================
# FLASK ROUTES
# ============================================================

@app.route("/")
def index():

    return render_template("index.html")


# ------------------------------------------------------------
# ANALYZE STARTUP
# ------------------------------------------------------------

@app.route("/analyze", methods=["POST"])
def analyze():
    # Accept both the current form field names and older template names.
    startup_idea = (
        request.form.get("startup_idea")
        or request.form.get("idea")
        or ""
    ).strip()

    data = {
        "startup_name": (
            request.form.get("startup_name")
            or request.form.get("name")
            or "My Startup"
        ).strip(),
        "startup_idea": startup_idea,
        "industry": request.form.get("industry", "").strip(),
        "target_audience": (
            request.form.get("target_audience")
            or request.form.get("customers")
            or request.form.get("target_customers")
            or ""
        ).strip(),
        "budget": request.form.get("budget", "").strip(),
        "location": request.form.get("location", "").strip()
    }

    print("\n========== ANALYZE BUTTON CLICKED ==========")
    print("Received form fields:", list(request.form.keys()))
    print("Startup idea received:", bool(data["startup_idea"]))

    if not data["startup_idea"]:
        flash("Please enter your startup idea before analyzing.", "error")
        return redirect(url_for("index"))

    try:
        result = analyze_startup(data)
        analysis_id = save_analysis(data, result)
        # Keep only a small database ID in the signed cookie, not the full report.
        session["latest_analysis_id"] = analysis_id

        return render_template("result.html", result=result)

    except Exception as error:
        print("Analysis route error:", repr(error))
        flash(f"Analysis failed: {error}", "error")
        return redirect(url_for("index"))


# ------------------------------------------------------------
# DOWNLOAD PDF
# ------------------------------------------------------------


@app.route("/download-pdf")
def download_pdf():

    try:
        # First, check the latest analysis ID stored in the session.
        analysis_id = session.get("latest_analysis_id")

        saved_analysis = (
            get_analysis_by_id(analysis_id)
            if analysis_id else None
        )

        # If session ID is missing, use the latest saved analysis.
        if not saved_analysis:
            with get_db_connection() as connection:
                row = connection.execute("""
                    SELECT *
                    FROM analyses
                    ORDER BY id DESC
                    LIMIT 1
                """).fetchone()

            saved_analysis = dict(row) if row else None

        if not saved_analysis or not saved_analysis.get("result"):
            flash(
                "No saved startup analysis found. Please analyze a startup first.",
                "error"
            )
            return redirect(url_for("index"))

        result = json.loads(saved_analysis["result"])

        if not isinstance(result, dict):
            raise ValueError("Invalid analysis report data.")

        pdf_buffer = generate_pdf(result)

        safe_name = "".join(
            character if character.isalnum() else "_"
            for character in result.get("startup_name", "Startup")
        )

        filename = f"{safe_name}_Analysis_Report.pdf"

        return send_file(
            pdf_buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename
        )

    except Exception as error:
        print("PDF generation error:", repr(error))

        flash(
            "Unable to generate the PDF report. Please try again.",
            "error"
        )

        return redirect(url_for("index"))


# ------------------------------------------------------------
# ANALYSIS HISTORY
# ------------------------------------------------------------

@app.route("/history")
def history():

    with get_db_connection() as connection:

        rows = connection.execute("""
            SELECT *
            FROM analyses
            ORDER BY id DESC
        """).fetchall()

    analyses = []

    for row in rows:

        item = dict(row)

        try:
            item["result"] = json.loads(
                item.get("result", "{}")
            )
        except (ValueError, TypeError):
            item["result"] = {}

        analyses.append(item)

    return render_template(
        "history.html",
        analyses=analyses
    )


# ------------------------------------------------------------
# DELETE HISTORY ITEM
# ------------------------------------------------------------

@app.route("/delete/<int:analysis_id>", methods=["POST", "GET"])
def delete_analysis(analysis_id):

    with get_db_connection() as connection:

        connection.execute(
            "DELETE FROM analyses WHERE id = ?",
            (analysis_id,)
        )

        connection.commit()

    flash(
        "Analysis deleted successfully.",
        "success"
    )

    return redirect(url_for("history"))


# ------------------------------------------------------------
# DASHBOARD
# ------------------------------------------------------------


@app.route("/dashboard")
def dashboard():
    with get_db_connection() as connection:

        # Total analyses
        total_analyses = connection.execute(
            "SELECT COUNT(*) FROM analyses"
        ).fetchone()[0]

        # Average score
        average_score = connection.execute(
            "SELECT AVG(overall_score) FROM analyses"
        ).fetchone()[0]

        # Feasibility counts
        high_potential = connection.execute("""
            SELECT COUNT(*) FROM analyses
            WHERE feasibility = 'High Potential'
        """).fetchone()[0]

        moderate_potential = connection.execute("""
            SELECT COUNT(*) FROM analyses
            WHERE feasibility = 'Moderate Potential'
        """).fetchone()[0]

        needs_improvement = connection.execute("""
            SELECT COUNT(*) FROM analyses
            WHERE feasibility = 'Needs Improvement'
        """).fetchone()[0]

        # All records for dashboard chart
        all_rows = connection.execute("""
            SELECT *
            FROM analyses
            ORDER BY id DESC
        """).fetchall()

    # Convert database rows into dictionaries
    records = []

    for row in all_rows:
        item = dict(row)

        item["idea"] = item.get("startup_idea", "")
        item["customers"] = item.get("target_audience", "")

        records.append(item)

    # Latest five analyses
    recent_analyses = records[:5]

    # Chart data
    chart_labels = [
        (item.get("startup_name") or item.get("startup_idea") or "Startup")[:25]
        for item in records[:10]
    ]

    chart_scores = [
        item.get("overall_score") or 0
        for item in records[:10]
    ]

    average_score = round(average_score or 0)

    return render_template(
        "dashboard.html",
        total_analyses=total_analyses,
        average_score=average_score,
        high_potential=high_potential,
        moderate_potential=moderate_potential,
        needs_improvement=needs_improvement,
        records=records,
        recent_analyses=recent_analyses,
        chart_labels=chart_labels,
        chart_scores=chart_scores
    )


@app.route("/compare", methods=["GET", "POST"])
def compare_startups():

    with get_db_connection() as connection:
        all_analyses = connection.execute("""
            SELECT id, startup_name, industry, overall_score, feasibility, created_at
            FROM analyses
            ORDER BY id DESC
        """).fetchall()

    analyses = [dict(row) for row in all_analyses]
    compared = []

    if request.method == "POST":

        selected_ids = request.form.getlist("analysis_ids")

        if len(selected_ids) < 2 or len(selected_ids) > 3:
            flash("Please select 2 or 3 startups to compare.", "error")
            return redirect(url_for("compare_startups"))

        try:
            selected_ids = [int(item) for item in selected_ids]
        except (ValueError, TypeError):
            flash("Invalid startup selection.", "error")
            return redirect(url_for("compare_startups"))

        if len(set(selected_ids)) != len(selected_ids):
            flash("Please select different startups.", "error")
            return redirect(url_for("compare_startups"))

        placeholders = ",".join("?" for _ in selected_ids)

        with get_db_connection() as connection:
            rows = connection.execute(
                f"""
                SELECT *
                FROM analyses
                WHERE id IN ({placeholders})
                """,
                selected_ids
            ).fetchall()

        if len(rows) != len(selected_ids):
            flash("One or more selected analyses were not found.", "error")
            return redirect(url_for("compare_startups"))

        for row in rows:
            item = dict(row)

            try:
                result = json.loads(item.get("result") or "{}")
                if not isinstance(result, dict):
                    result = {}
            except (ValueError, TypeError):
                result = {}

            # Normalize scores from both old and new saved records.
            score_mapping = {
                "problem_score": ("problem_score", "innovation_score"),
                "industry_score": ("industry_score", "market_demand_score"),
                "customer_score": ("customer_score", "customer_demand_score"),
                "location_score": ("location_score", "execution_score"),
                "competition_score": ("competition_score",),
                "revenue_model_score": ("revenue_model_score",),
                "scalability_score": ("scalability_score",)
            }

            for target_key, possible_keys in score_mapping.items():
                score = None

                for key in possible_keys:
                    value = result.get(key)

                    if value is not None and value != "":
                        try:
                            score = max(0, min(100, int(float(value))))
                            break
                        except (ValueError, TypeError):
                            continue

                if score is None:
                    score = 0

                result[target_key] = score

            # Normalize startup details.
            result["idea"] = (
                result.get("idea")
                or result.get("startup_idea")
                or item.get("startup_idea")
                or "Not available"
            )

            result["customers"] = (
                result.get("customers")
                or result.get("target_audience")
                or item.get("target_audience")
                or "Not available"
            )

            result["budget"] = (
                result.get("budget")
                or result.get("estimated_budget")
                or item.get("budget")
                or "Not available"
            )

            result["location"] = (
                result.get("location")
                or item.get("location")
                or "Not available"
            )

            item["result"] = result
            compared.append(item)

        # Preserve user's selection order.
        compared.sort(
            key=lambda item: selected_ids.index(item["id"])
        )

    return render_template(
        "compare.html",
        analyses=analyses,
        compared=compared
    )


# ============================================================
# APPLICATION START
# ============================================================

if __name__ == "__main__":

    init_db()

    print("\n" + "=" * 55)
    print("       STARTUP ANALYZER AI")
    print("=" * 55)
    print("Server URL: http://127.0.0.1:5000")
    print("Press CTRL + C to stop the server.")
    print("=" * 55 + "\n")

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )