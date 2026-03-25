"""
Deep DD Report Generator — Python pipeline modules.

This package provides the complete pipeline for generating professional
investment research PDFs from YouTube signal data + Dexter AI analysis.

Modules:
    stock_loader        Load & enrich stock data from ticker_scores.json + insights.json
    dexter_runner       Run Dexter headless agent with checkpoint/resume support
    verdict_extractor   Parse structured verdicts from Dexter analysis text
    executive_summary   Generate CIO-style briefing via LLM (DeepSeek/OpenAI-compatible)
    pdf_report          Professional PDF report with charts, tables, and insight cards
    json_report         Structured JSON export for programmatic consumption

Pipeline flow:
    stock_loader.load_stocks()
        -> dexter_runner.run_all_stocks()
        -> verdict_extractor.build_verdicts()
        -> executive_summary.generate_executive_summary()
        -> pdf_report.build_report()
        -> json_report.save_json_report()
"""
