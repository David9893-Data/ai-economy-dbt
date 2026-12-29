{{ config(materialized='semantic_view', static_analysis='off') }}

-- Couche sémantique lue par Cortex Analyst.
-- Grain du mart : 1 ligne = secteur x pays x année.
-- Les scores sont des moyennes SIMPLES des lignes du mart (non pondérées).

TABLES (
  risk AS {{ ref('mart_sector_risk') }}
    PRIMARY KEY (year, country, industry_sector)
    WITH SYNONYMS = ('sector risk', 'risque sectoriel')
    COMMENT = 'Automation risk by sector, country and year'
)

DIMENSIONS (
  risk.year AS year
    WITH SYNONYMS = ('année')
    COMMENT = 'Calendar year of the observation',
  risk.region AS region
    WITH SYNONYMS = ('région', 'zone')
    COMMENT = 'World region of the country',
  risk.income_group AS income_group
    WITH SYNONYMS = ('groupe de revenu', 'niveau de revenu')
    COMMENT = 'Income group of the country',
  risk.country AS country
    WITH SYNONYMS = ('pays')
    COMMENT = 'Country name',
  risk.industry_sector AS industry_sector
    WITH SYNONYMS = ('secteur', 'industrie', 'sector')
    COMMENT = 'Industry sector',
  risk.risk_tier AS risk_tier
    WITH SYNONYMS = ('niveau de risque', 'risk level')
    COMMENT = 'Tier from the composite score: 01_critical (>= 0.87), 02_high (>= 0.80), 03_moderate (>= 0.65), 04_low'
)

METRICS (
  risk.avg_composite_risk AS AVG(composite_risk_score)
    WITH SYNONYMS = ('score de risque', 'risque moyen', 'risk score')
    COMMENT = 'Average composite risk score, 0 to 1. Higher means more exposed',
  risk.avg_automation_risk AS AVG(automation_risk_score)
    WITH SYNONYMS = ('risque d''automatisation')
    COMMENT = 'Average automation risk score, one component of the composite score',
  risk.avg_ai_adoption_index AS AVG(ai_adoption_index)
    WITH SYNONYMS = ('adoption de l''IA')
    COMMENT = 'Average AI adoption index (workforce source)',
  risk.ai_layoffs AS SUM(total_ai_layoffs)
    WITH SYNONYMS = ('annonces de licenciements liés à l''IA')
    COMMENT = 'Sum of layoff announcements citing AI. Counts announcements, not people',
  risk.avg_pct_displaced AS AVG(pct_workforce_displaced)
    WITH SYNONYMS = ('part des emplois déplacés', 'emplois déplacés')
    COMMENT = 'Average share of the workforce displaced, in percent. Default measure of displaced jobs, all countries and sectors',
  risk.avg_pct_new_roles AS AVG(pct_workforce_new_roles)
    WITH SYNONYMS = ('part des nouveaux rôles', 'nouveaux rôles')
    COMMENT = 'Average share of new roles created, in percent. Default measure of new roles, all countries and sectors',
  risk.net_pct_displaced AS AVG(pct_workforce_displaced) - AVG(pct_workforce_new_roles)
    WITH SYNONYMS = ('écart entre emplois déplacés et nouveaux rôles', 'solde des emplois', 'pertes nettes')
    COMMENT = 'Displaced share minus new roles share, in percentage points. Positive means more jobs displaced than created',
  risk.survey_jobs_created AS SUM(corporate_jobs_created)
    WITH SYNONYMS = ('nombre d''emplois créés', 'postes créés')
    COMMENT = 'Number of jobs created, only for questions asking how many. Surveyed companies only: 2023-2026, 30 countries and 7 sectors',
  risk.survey_jobs_displaced AS SUM(corporate_jobs_displaced)
    WITH SYNONYMS = ('nombre d''emplois supprimés', 'postes supprimés')
    COMMENT = 'Number of jobs displaced, only for questions asking how many. Surveyed companies only: 2023-2026, 30 countries and 7 sectors',
  risk.sector_country_count AS COUNT(DISTINCT country || '|' || industry_sector)
    WITH SYNONYMS = ('nombre de couples secteur-pays')
    COMMENT = 'Number of distinct sector and country pairs'
)

COMMENT = 'AI automation risk by sector, country and year'

AI_SQL_GENERATION '2026 covers only Q1 and Q2: the last full year is 2025, so use 2025 for the latest year and warn when 2026 is compared with full years. If no year is given, use all available years and say so. Scores are simple unweighted averages. ai_layoffs counts announcements, never people laid off. In French, industrie as a sector means Manufacturing & Industry. Revenu intermédiaire means both Upper Middle Income and Lower Middle Income.'

AI_QUESTION_CATEGORIZATION 'Refuse questions about salaries, unemployment, named companies, forecasts for years absent from the data, or causes: this view does not contain them.'
