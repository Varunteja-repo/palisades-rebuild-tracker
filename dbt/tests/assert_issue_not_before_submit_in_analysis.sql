-- Rows used for statistics must never have a negative time-to-issue.
select permit_nbr, submitted_date, issue_date
from {{ ref('fct_permits') }}
where in_analysis and days_to_issue < 0
