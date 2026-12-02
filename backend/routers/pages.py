import re

import markdown
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from ..auth.permissions import PERM_QA, CurrentUser
from ..config import settings
from ..db import get_db
from ..ebas_masterdata import ebas_flag_validity
from ..models import Institution
from ..people import admin_contacts, institution_label
from ..stations import list_stations
from ..web import _template_context, page_user, pop_error, public, templates

router = APIRouter()


@router.get("/", dependencies=[Depends(public)])
def root() -> RedirectResponse:
    return RedirectResponse(url="/Home/Index", status_code=302)


@router.get("/Home/Index", response_class=HTMLResponse, dependencies=[Depends(public)])
def home_page(request: Request):

    start_page = (
        settings.start_page_content_path.read_text(encoding="utf-8")
        if settings.start_page_content_path.exists()
        else ""
    )
    return templates.TemplateResponse(
        request,
        "home.html",
        _template_context(request, "Home Page", start_page_content=start_page),
    )


@router.get("/Home/Error", response_class=HTMLResponse, dependencies=[Depends(public)])
def error_page(request: Request) -> HTMLResponse:
    # A fixed message: text from the address (e.g. ?message=) would let a link
    # show any message on the site, such as a fake instruction
    return templates.TemplateResponse(
        request,
        "error.html",
        _template_context(
            request, "Error", message="An error occurred while processing your request."
        ),
    )


simple_pages = {
    "QuickStart": "quickstart.html",
    "Import": "import.html",
    "ExportData": "export_data.html",
}


for page_name, template_name in simple_pages.items():

    @router.get(
        f"/{page_name}",
        response_class=HTMLResponse,
        dependencies=[Depends(page_user)],
    )
    def simple_page(request: Request, page_name=page_name, template_name=template_name):
        return templates.TemplateResponse(
            request,
            template_name,
            _template_context(request, page_name),
        )


@router.get("/QATool", response_class=HTMLResponse, dependencies=[Depends(page_user)])
def qa_tool_page(request: Request):
    return templates.TemplateResponse(
        request,
        "qa_tool.html",
        # For the "Valid" filter of the plots
        _template_context(request, "QATool", flag_validity=ebas_flag_validity()),
    )


def user_guide_sections() -> list[dict[str, str]]:
    """The tabs of the help page: one per Markdown file of the user guide, in file
    name order. The title is the file's first heading, the id the file name without
    its number (01-getting-started.md -> getting-started)."""
    sections = []
    for path in sorted(settings.user_guide_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title, _, body = text.partition("\n")
        sections.append(
            {
                "id": re.sub(r"^\d+-", "", path.stem),
                "title": title.lstrip("# ").strip(),
                "html": markdown.markdown(body, extensions=["tables", "fenced_code"]),
            }
        )
    return sections


# Public: also for signed-out users (how to get an account)
@router.get("/Help", response_class=HTMLResponse, dependencies=[Depends(public)])
def help_page(request: Request):
    return templates.TemplateResponse(
        request,
        "help.html",
        _template_context(request, "Help", sections=user_guide_sections()),
    )


# Sub-tabs of the Manage page: (key, label, url, admins only)
MANAGE_TABS = [
    ("datasets", "Datasets", "/Manage", False),
    ("people", "People", "/Manage/People", False),
    ("institutions", "Institutions", "/Manage/Institutions", False),
    ("stations", "Stations", "/Manage/Stations", False),
    ("users", "Users", "/Manage/Users", True),
]


def _manage_page(
    request: Request,
    db: Session,
    user: CurrentUser,
    template: str,
    tab: str,
    title: str,
    **kwargs,
):
    """Render a tab of the Manage page for the signed-in `user`."""
    return templates.TemplateResponse(
        request,
        template,
        _template_context(
            request,
            title,
            manage_tab=tab,
            manage_tabs=[
                (key, label, url)
                for key, label, url, admins_only in MANAGE_TABS
                if user.is_admin or not admins_only
            ],
            admin_contacts=admin_contacts(db),
            **kwargs,
        ),
    )


@router.get("/Manage", response_class=HTMLResponse)
def manage_datasets_page(
    request: Request,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(page_user),
):
    return _manage_page(request, db, user, "manage.html", "datasets", "Datasets")


@router.get("/Manage/Metadata", response_class=HTMLResponse)
def dataset_metadata_page(
    request: Request,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(page_user),
):
    return _manage_page(
        request, db, user, "dataset_metadata.html", "datasets", "Dataset metadata"
    )


@router.get("/Manage/People", response_class=HTMLResponse)
def manage_people_page(
    request: Request,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(page_user),
):
    return _manage_page(request, db, user, "people.html", "people", "People", section="people")


@router.get("/Manage/Institutions", response_class=HTMLResponse)
def manage_institutions_page(
    request: Request,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(page_user),
):
    return _manage_page(
        request, db, user, "people.html", "institutions", "Institutions", section="institutions"
    )


@router.get("/Manage/Stations", response_class=HTMLResponse)
def manage_stations_page(
    request: Request,
    station_created: str | None = None,
    updated: str | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(page_user),
):
    institutions = db.exec(select(Institution).order_by(Institution.name)).all()
    labels = {institution.id: institution_label(institution) for institution in institutions}
    stations = [
        {
            **station,
            "institution": labels.get(station["institution_id"], ""),
            "metadata_visible": user.can(PERM_QA, station["code"]),
        }
        for station in list_stations(db)
    ]
    return _manage_page(
        request,
        db,
        user,
        "stations.html",
        "stations",
        "Stations",
        stations=stations,
        institutions=[{"id": i, "label": label} for i, label in labels.items()],
        is_admin=user.is_admin,
        station_created=station_created,
        updated=updated,
        error_message=pop_error(request),
    )


@router.get("/People", dependencies=[Depends(public)])
def people_page_moved() -> RedirectResponse:
    return RedirectResponse(url="/Manage/People", status_code=301)
