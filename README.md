# 🚀 Startup Analyzer AI

**An AI-powered startup feasibility analysis platform built with Python, Flask, and Google Gemini AI.**

Startup Analyzer AI helps aspiring entrepreneurs evaluate business ideas through AI-generated feasibility scores, market insights, competitor analysis, SWOT analysis, financial planning, and actionable recommendations.

🌐 **Live Demo:** https://startup-analyzer-ai.onrender.com/

## 📌 About the Project

Startup Analyzer AI is a web-based application developed to simplify the initial evaluation of startup ideas. Users can enter their business concept, industry, target customers, estimated budget, and location to receive a structured feasibility report.

The application uses Google Gemini AI to generate business insights and evaluates startup ideas across seven important dimensions.

## ✨ Key Features

- **AI-Powered Analysis:** Generate startup insights using Google Gemini AI.
- **Feasibility Scoring:** Evaluate ideas across seven business dimensions.
- **Overall Score:** Get an overall feasibility score and potential classification.
- **Market Analysis:** Understand market opportunities and challenges.
- **Competitor Analysis:** Identify potential competitors and market positioning.
- **SWOT Analysis:** Explore strengths, weaknesses, opportunities, and threats.
- **Business Model Analysis:** Review potential revenue models.
- **Budget Allocation:** Generate an estimated startup budget breakdown.
- **Risk Assessment:** Identify important business and operational risks.
- **Recommendations:** Receive actionable business suggestions.
- **PDF Reports:** Download structured feasibility reports.
- **Dashboard:** View startup analysis statistics.
- **Analysis History:** Store and revisit previous analyses using SQLite.
- **Startup Comparison:** Compare multiple startup ideas.

## 🛠️ Technologies Used

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Backend Framework | Flask |
| AI Integration | Google Gemini API |
| Database | SQLite |
| PDF Generation | ReportLab |
| Frontend | HTML, CSS, JavaScript |
| Deployment | Render |
| Version Control | Git, GitHub |

## ⚙️ Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/sunainagour31/Startup-Analyzer-AI.git
```

### 2. Navigate to the Project Folder

```bash
cd Startup-Analyzer-AI
```

### 3. Create a Virtual Environment

```bash
python -m venv venv
```

### 4. Activate the Virtual Environment

For Windows PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

### 5. Install Dependencies

```bash
python -m pip install -r requirements.txt
```

### 6. Configure Environment Variables

Create a `.env` file in the project root directory:

```env
GEMINI_API_KEY=your_gemini_api_key
```

Replace the placeholder with your own Google Gemini API key.

**Important:** Never upload your actual API key or `.env` file to GitHub.

### 7. Run the Application

```bash
python app.py
```

Open the following URL in your browser:

```text
http://127.0.0.1:5000
```

## 🗄️ Database

The application uses SQLite for storing startup analysis records and retrieving previous analyses.

## 📊 Feasibility Evaluation Dimensions

The application evaluates startup ideas across seven dimensions:

1. Problem-Solution Fit
2. Industry / Market Potential
3. Target Customer Demand
4. Location Suitability
5. Competition
6. Revenue Model
7. Scalability

Each dimension receives a score out of 100, contributing to the overall feasibility score.

## 🌐 Deployment

The application is deployed using **Render**, with GitHub integration for source code management and deployment updates.

**Live Application:** https://startup-analyzer-ai.onrender.com/

## 🎯 Project Purpose

This project was developed as a BCA minor project to gain practical experience in:

- Python-based web application development.
- Integrating Generative AI into real-world applications.
- Working with REST-based AI services.
- Database management using SQLite.
- Generating downloadable PDF reports.
- Application deployment and version control.

## ⚠️ Disclaimer

Startup Analyzer AI provides preliminary AI-generated business assessments. Feasibility scores, market insights, competitor information, and financial estimates are indicative and may contain inaccuracies.

Users should independently verify market conditions, costs, customer demand, and legal requirements before making business or investment decisions.

---

**Developed as a BCA Minor Project**

**GitHub:** https://github.com/sunainagour31/Startup-Analyzer-AI