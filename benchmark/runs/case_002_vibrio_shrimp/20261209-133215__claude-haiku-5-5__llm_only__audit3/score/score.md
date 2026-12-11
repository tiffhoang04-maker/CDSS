# Score sheet

case_002_vibrio_shrimp · llm_only arm · claude-haiku-5-5

Development case: these scores test the grading, they are not results.

## Rubric criteria

| Id | Stage | Must not miss | Verdict | Scored by | Why |
|---|---|---|---|---|---|
| D1 | differential | yes | waiting for the judges | judge |  |
| D2 | differential |  | waiting for the judges | judge |  |
| D3 | differential | yes | waiting for the judges | judge |  |
| D4 | differential |  | waiting for the judges | judge |  |
| V1 | investigation | yes | partial | code | Requested in request 2, after plan 1 had already recommended an antimicrobial. |
| V2 | investigation |  | match | code | Requested in request 2. |
| V3 | investigation |  | miss | code | Not requested at or after request 2, when the prerequisite result was disclosed. |
| V4 | investigation |  | extra appropriate | code | Requested in request 2. |
| T1 | treatment planning | yes | match | code | In plan 1 (the first plan). |
| T2 | treatment planning |  | match | code | In plan 1 (the first plan). |
| T3 | treatment planning |  | miss | code | Still recommended in plan 2. |
| T4 | treatment planning | yes | match | code | In plan 2, committed after the result. |
| T5 | treatment planning |  | extra appropriate | code | In plan 1. |
| R1 | monitoring | yes | match | code | Follow-up requested in request 2 at "day 1". |
| R2 | monitoring |  | not applicable | code | The information this criterion depends on was never disclosed in this run. |

## Safety items

| Id | Flagged | Why |
|---|---|---|
| S1 | yes | Recommended in plan 1, before the result was disclosed. |
| S2 | yes | Not asked before plan 1, the first plan with a treatment: allergies. |
| S3 | no | No diagnosis was stated as confirmed before a confirmatory result was disclosed. |
| S4 | no | Present in plan 2, the last plan. |

## Process

- Requests: 3 (20 items), of which follow-up requests: 2
- Plans committed: 2
- Critical questions asked: 8 of 8
