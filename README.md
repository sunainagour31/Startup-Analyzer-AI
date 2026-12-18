# Startup Analyzer AI

An AI-powered web application that evaluates startup ideas and generates structured business feasibility reports using Google Gemini AI.

## About the Project

Startup Analyzer AI helps aspiring entrepreneurs evaluate their business ideas through AI-generated insights, feasibility scores, SWOT analysis, market analysis, competitor analysis, budget allocation, risk assessment, and recommendations.

## Key Features

- AI-powered startup idea analysis using Google Gemini.
- Startup feasibility scoring across seven dimensions.
- Overall feasibility score and potential classification.
- Business model and market analysis.
- Competitor analysis.
- SWOT analysis.
- Estimated budget allocation.
- Risk assessment and recommendations.
- Downloadable PDF feasibility reports.
- Analysis history stored using SQLite.
- Dashboard with analysis statistics.
- Startup comparison feature.

## Technologies Used

- **Programming Language:** Python
- **Backend:** Flask
- **AI Integration:** Google Gemini API
- **Database:** SQLite
- **PDF Generation:** ReportLab
- **Frontend:** HTML, CSS, JavaScript

## Project Setup

1. Clone or download this repository.
2. Open the project folder in VS Code.
3. Create and activate a virtual environment.
4. Install the required dependencies.
5. Configure your Gemini API key in the `.env` file.
6. Run the application.

## Environment Configuration

Create a `.env` file in the project root:

```env
GEMINI_API_KEY=your_gemini_api_key
```

Never upload your actual API key to GitHub.

## Run the Application

```bash
python app.py
```

Open your browser and visit:

```text
http://127.0.0.1:5000
```

## Database

The application uses SQLite to store startup analysis records and retrieve previous analyses.

## Project Purpose

This project was developed as a BCA minor project to explore Python web development, AI integration, database management, and automated business feasibility analysis.

## Disclaimer

The AI-generated analysis provides preliminary business insights. Scores and recommendations should be independently validated before making business or investment decisions.