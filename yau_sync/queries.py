"""Minimal read-only GraphQL queries, verified against the live YAU admin API (2026-12-22).

Field names come from the admin site's own queries; we ask only for what the
reports need. Never add payment-card fields (paymentMethod, payments.data,
lastFour, expiry, nameOnCard) or medical/allergy fields.
"""

EVENTS = """
query eventsQuery($input: EventSearchInput, $paging: PagingInput) {
  franchiseEvents(input: $input, paging: $paging) {
    paging { page pageSize total }
    results {
      id code label effectiveName status published capacity
      activeEnrollments effectiveActiveEnrollments grossRevenue refunds
      ageFrom ageTo ageFromMonths ageToMonths ageRangeLabel
      weekdays startDate endDate startTime endTime timeLabel
      monthlyFee upfrontFee registrationFee annualFee
      program { id name franchisorId }
      franchise { id }
      location {
        id name type address city state zipcode
        locationTerritoryOverrides { franchisorId territoryId outOfTerritory }
      }
      effectiveLocationName isHidePricingOnSearch
      dateCounts { totalActiveDatesCount }
    }
  }
}"""

# input.status takes a list of status names, e.g. ["Active"] (see registrationFilters).
REGISTRATIONS = """
query registrationSearch($input: RegistrationSearchInput, $paging: PagingInput) {
  registrationSearch(input: $input, paging: $paging) {
    paging { page pageSize total }
    results {
      id status created updated price expirationDate
      event { id code effectiveName }
      participant { id firstName birthdate }
      account { id firstName lastName fullName email phone }
    }
  }
}"""

# input.dateFrom / input.dateTo filter by order date (YYYY-MM-DD).
# payments: only id/date/amount/outcome/type (charge or refund). Never payments.data or paymentMethod.
ORDERS = """
query orderSearchQuery($input: OrderSearchInput, $paging: PagingInput) {
  orderSearch(input: $input, paging: $paging) {
    page pageSize pageTotal total
    results {
      id created billDate status orderType price paid balance
      account { id }
      payments { id created amount wasSuccessful type }
      lineItems {
        id registrationId type category description amount quantity netAmount
        lineItemEvent { id code program { id name } }
      }
    }
  }
}"""

# Territories: one per brand (franchisorId), each with its list of zip codes.
FRANCHISE_TERRITORIES = """
query franchiseTerritories($franchiseId: ID!) {
  franchiseTerritories(franchiseId: $franchiseId) { id code name franchisorId zipcodes { zipcode } }
}"""

# defaultOutOfTerritoryMap: {franchisorId: territoryId} that out-of-area locations are booked to.
FRANCHISE_SETTINGS = """
query franchise($id: ID!) {
  franchise(id: $id) {
    id parentFranchiseId
    settings { defaultOutOfTerritoryMap }
    parentFranchise { id settings { defaultOutOfTerritoryMap } }
  }
}"""
