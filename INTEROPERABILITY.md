# INTEROPERABILITY

VitalX includes development/demo boundaries for FHIR R4, HL7 v2 and DICOM/PACS.

FHIR projections cover Patient, Encounter, Observation, Condition, Medication/MedicationRequest/MedicationAdministration, DiagnosticReport, ServiceRequest, Procedure, AllergyIntolerance, Practitioner, Organization, Location and additional document/specimen/device resources where available.

HL7 v2 supports ADT/ORM/ORU parsing/generation and an integration queue/ACK boundary.

DICOM/PACS stores study metadata including accession number, study UID, modality and PACS reference metadata. External PACS/HIE/LIS endpoints are not represented as connected unless configured.
