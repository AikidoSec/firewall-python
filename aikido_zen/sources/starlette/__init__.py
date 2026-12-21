"""
Starlette wrapping is subdivided in two parts :
- starlette.applications : Wraps __call__ on Starlette class to run "init" stage,
    pre_response code for every request and post_response code for every response.
- starlette.routing : request_response function : Read the body before the route runs.

Folder also includes helper functions : 
- extract_data_from_request, which will extract the data from a request object safely,
    e.g. body, json, form. This also saves it inside the current context.
"""

import aikido_zen.sources.starlette.starlette_applications
import aikido_zen.sources.starlette.starlette_routing
