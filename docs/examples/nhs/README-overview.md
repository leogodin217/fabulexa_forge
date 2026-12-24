## overview

An acute NHS hospital trust over three years, from the start of 2023 to the
end of 2025: its patients, the consultants, wards and clinics that treat them,
and what happened to each patient along the way.

Some patients come as emergencies, others for planned care. They are seen in
A&E, admitted to a ward, booked into an outpatient clinic, sent for tests,
treated for cancer or operated on, then followed up after discharge and asked
how it went. One patient can take several of these paths, and some of them
more than once. Consultants and beds are limited, and now and then a patient
has to wait for one. Clinics and operating lists work from an appointment
diary. Demand rises every winter, most of all in the winter of 2024 to 2025,
and the wait for a planned operation in general medicine grows from about
two months to more than five.

There are 15,359 patients, 33 consultants and 10 wards with 75 beds between
them. Over the three years 9,580 appointments were booked, and 119,757
clinical events were recorded.

Start with one patient. Take an id from `patients`, read that patient's rows
in `clinical_events` in time order, and you have their story: which path,
which visit, what happened next. Then look at `appointments`: how many were
attended, and how many did the patient miss? Two things to know before you
count. An appointment can be booked for a date after the data ends, in some
cases months after, so some are still only confirmed. And
`clinical_events.pathway_number` counts from 1 on each path, so one visit is
the patient, the path and that number together.
