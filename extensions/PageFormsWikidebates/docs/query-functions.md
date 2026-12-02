# Native parser functions for query forms

The optional literal `query function=#function:mode` attribute in a
`for template` tag changes only the serialized query call in RunQuery and
embedded RunQuery contexts. The original template name remains the logical
input group (including the existing URL parameters, form field names and
list serialization). Ordinary edit forms still serialize template calls.
The fields must explicitly declare their input type and semantic property
where needed, because the logical group need not be an existing template page.

## Wikidebates FR migration

After deploying the new fork and verifying the existing #wksearch parser
function, replace only the following lines in the three Formulaire pages:

| Form | Old | New |
| --- | --- | --- |
| Recherche avancée | `{{{for template\|Recherche avancée}}}` | `{{{for template\|Recherche avancée\|query function=#wksearch:advanced}}}` |
| Recherche par mots-clés | `{{{for template\|Recherche par mots-clés}}}` | `{{{for template\|Recherche par mots-clés\|query function=#wksearch:keywords}}}` |
| Nuage de recherche | `{{{for template\|Nuage de recherche}}}` | `{{{for template\|Nuage de recherche\|query function=#wksearch:cloud}}}` |

Leave the fields, help text, form redirects, and links unchanged. Test a new
query and a bookmarked URL with _run in each form (including multi-value
filters and author/keyword autocomplete). Only after confirming the three
searches, archive the corresponding template pages using the existing
moveBatch script with --noredirects. Do not archive the Formulaire pages.
If a direct transclusion of one of the templates remains elsewhere, migrate
it before moving the template. The logical name in a form is not a template
transclusion. No database update is needed.

Rollback: restore the archived template pages (with their history), then
remove the optional query function attributes. Do not roll back the fork
while the template pages remain archived.
