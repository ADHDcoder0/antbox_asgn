# CUSTOMER HANDOVER

## 1. DIAGNOSIS : Where Money Is at Risk

AS OF 31st December 2026 , swifShip Logistics has identified more than 18K in potential across 18 finacial and operationa; exposure exceptions
    - from reconcliation of ERP orders 
    - carrier tracking records 
    - billing invoices 

Exposure is divided into to areas 
    1. Potential Billing Recovery - estd 6.6K+ (including overcharges and unmatched invoices)
    2. SLA breaches and Stalled shipment - estd 11.6k 

Some of these issues represents immediate billing concers 
Other requires timely intercention to precent further financial losses and customer dissatisfaction 

### Financial and Operational Exposure Breakdown

The reconciliation identified **$18,241 in potential financial and operational exposure across 18 exceptions**. The exposure is divided into billing discrepancies that require financial review and shipment-related issues that need operational intervention.

| Exposure Category | Amount at Risk | Description |
|---|---:|---|
| Carrier Billing Overcharges | $5,191 | Incorrect charges, cancelled-order bills, and duplicate invoices |
| Orphan Invoice | $1,450 | Invoice with no matching ERP order |
| SLA Breaches | $9,400 | Financial exposure associated with missed delivery commitments |
| Stalled Shipments | $2,200 | Shipments with no tracking update for more than 48 hours |
| **Total Exposure** | **$18,241** | **18 identified exceptions** |


### Risk Concentration 

The exposure is concentrated among a few carriers wit BOLT accounting for $6,648 and FAST for $5,943.
Enterprise customers account for 14k+ or nearly 78.4% of total exposure.
This makes delayed Enterprise shipment and carrier billing discrepancies the most important areas to be addressed by the operations team 


### Top 3 Priorities 

1. Resolve overdue Enterprise Shipments : Investigate ORD-2003 and ORD-2004 it sums up to 5k in exposure
2. Address SLA breaches :  Review on ORD-2001 and ORD-2002 accounts for 4.4K in exposure
3. Investigate stalled shipments : Investigate on ORD-2005 and ORD-2006 before they become missed dilivery commitments 

** Potential recovery term is used above mainly because platform is identify amounts that may be disputed or hel but it doesnot implies that amount can directly be recovered.

## 2. How the Platform Works and How Operations Uses It

### How the Platform works 

1. The platform brings together data from 3 main sources namely 
    -ERP orders, 
    -Carrier tracking records, and 
    -Billing invoices

2. During ingestion, records are checked for missing or invalid information, duplicate entries, and formatting issues

3. Once Data is loaded 
    1. Platform compares orders with their corresponding tracking events and carrier invoices
    2. checks whether shipments have met their delivery commitments, whether invoices match the contracted carrier rates, and whether any orders or invoices have inconsistencies
    3. Tracking events are evaluated using their actual event timestamps so that the latest shipment status is determined correctly, even when records arrive out of order

    The results are presented as financial and operational exceptions on the dashboard.


### How The Operations team uses the dashboard 

1. Review the daily overview:
        -Start with key figures including total exposures
        -SLA breach rate , billing overcharges 
        -quarantined records.

2. Identify problem areas: 
        -Use the filters to narrow expections by provided filter tags like carrier , customer tier or exception type
        -Team can switch between table and graph view to examine distribution

3. Investigate an exception 
        -Select an exception to inspect its realted ERP order , tracking history and billing information together. Helps the operator to understand why wxception are flaged

4. Review recommended actions :
        -Use the identified root causesa dn supporting information to decide whether the involved 
            -invoice should be disputed
            -shipment should be escalated
            -customer should recieve an update

5. Review generated communication : 
        -platform can prepare a carrier dispute notice and a customer update information from reconciliation result
        -should be reviewed by sensible employee 

6. Handle records requiring attention : 
        Quaratined records need to be investigated because they could not pass the normal validation process.

    Note: Potential recovery refers to amounts identified for dispute or financial review. These amounts have not necessarily been recovered or credited.

****Everthing in this doc is hand written excpet the tables 