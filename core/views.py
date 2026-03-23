from django.shortcuts import get_object_or_404, render, redirect
from django.contrib.auth.views import LoginView
from django.utils import timezone
from django.db.models import Q
import csv
from django.http import HttpResponse, JsonResponse, FileResponse
from django.contrib.auth import login, authenticate
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.views.decorators.http import require_POST
from .forms import CustomLoginForm, StudentRegisterForm, StudentProfileForm, EditProfileForm, UploadedDocumentForm, StudentMessageForm, AdminMessageResponseForm, AnnouncementForm
from .models import Notification, StudentProfile, Scholarship, Application, UploadedDocument, ApplicationStatusHistory, StudentMessage, Announcement
from django.contrib.auth.models import User
from django.core.paginator import Paginator
import zipfile
from io import BytesIO
import os
from django.conf import settings




def admin_required(view_func):
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_staff:
            raise PermissionDenied
        return view_func(request, *args, **kwargs)
    return wrapper


def home(request):
    return render(request, 'core/home.html')

def login_view(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(request, username=username, password=password)

        if user is not None:
            login(request, user)

            if not request.POST.get('remember'):
                request.session.set_expiry(0)

            return redirect('dashboard')
        else:
            messages.error(request, 'Invalid username or password.')

    return render(request, 'core/login.html')

class CustomLoginView(LoginView):
    template_name = 'core/login.html'
    authentication_form = CustomLoginForm

    def form_valid(self, form):
        remember = self.request.POST.get('remember')

        if not remember:
            self.request.session.set_expiry(0)

        return super().form_valid(form)
    
def register(request):
    if request.method == 'POST':
        user_form = StudentRegisterForm(request.POST)
        profile_form = StudentProfileForm(request.POST)

        if user_form.is_valid() and profile_form.is_valid():
            user = user_form.save()
            StudentProfile.objects.create(
                user=user,
                student_number=profile_form.cleaned_data['student_number'],
                course=profile_form.cleaned_data['course'],
                year_level=profile_form.cleaned_data['year_level'],
                gpa=profile_form.cleaned_data['gpa'],
                contact_number=profile_form.cleaned_data['contact_number'],
                address=profile_form.cleaned_data['address'],
            )
            login(request, user)
            return redirect('dashboard')
    else:
        user_form = StudentRegisterForm()
        profile_form = StudentProfileForm()

    return render(request, 'core/register.html', {
        'user_form': user_form,
        'profile_form': profile_form
    })

@login_required
def dashboard(request):
    profile = StudentProfile.objects.filter(user=request.user).first()
    return render(request, 'core/dashboard.html', {'profile': profile})

@login_required
def scholarship_list(request):
    scholarships = Scholarship.objects.all().order_by('-deadline')
    keyword = request.GET.get('keyword', '').strip()
    status = request.GET.get('status', '').strip()

    if keyword:
        scholarships = scholarships.filter(
            Q(title__icontains=keyword) | Q(description__icontains=keyword)
        )

    if status == 'open':
        scholarships = scholarships.filter(is_open=True)
    elif status == 'closed':
        scholarships = scholarships.filter(is_open=False)
    
    context = {
        'scholarships': scholarships,
        'keyword': keyword,
        'status': status,
    }
    
    return render(request, 'core/scholarship_list.html', context)


@login_required
def scholarship_detail(request, scholarship_id):
    scholarship = get_object_or_404(Scholarship, id=scholarship_id)
    return render(request, 'core/scholarship_detail.html', {
        'scholarship': scholarship
    })

@login_required
def apply_scholarship(request, scholarship_id):
    if request.method != 'POST':
        scholarship = get_object_or_404(Scholarship, id=scholarship_id)
        return render(request, 'core/apply_scholarship.html', {
            'scholarship': scholarship
        })
    
    scholarship = get_object_or_404(Scholarship, id=scholarship_id)
    profile = StudentProfile.objects.filter(user=request.user).first()

    if not profile:
        messages.error(request, 'No student profile is linked to this account.')
        return redirect('scholarship_detail', scholarship_id=scholarship.id)

    if scholarship.is_closed():
        messages.error(request, 'This scholarship is already closed. You can no longer apply.')
        return redirect('scholarship_detail', scholarship_id=scholarship.id)

    existing_application = Application.objects.filter(
        student=profile,
        scholarship=scholarship
    ).first()

    if existing_application:
        messages.warning(request, 'You have already applied to this scholarship.')
        return redirect('scholarship_detail', scholarship_id=scholarship.id)

    if profile.gpa < scholarship.min_gpa:
        messages.error(request, 'You are not eligible because your GPA does not meet the scholarship requirement.')
        return redirect('scholarship_detail', scholarship_id=scholarship.id)

    application = Application.objects.create(
        student=profile,
        scholarship=scholarship,
        status='Pending'
    )

    for requirement in scholarship.requirements.all():
        file = request.FILES.get(f'requirement_{requirement.id}')
        if file:
            UploadedDocument.objects.create(
                application=application,
                requirement=requirement,
                file=file
            )

    messages.success(request, 'Your application has been submitted successfully.')
    return redirect('my_applications')


@login_required
def my_applications(request):
    profile = get_object_or_404(StudentProfile, user=request.user)
    applications = Application.objects.filter(student=profile).order_by('-applied_at')

    return render(request, 'core/my_applications.html', {
        'applications': applications
    })

@login_required
def upload_documents(request, application_id):
    profile = get_object_or_404(StudentProfile, user=request.user)
    application = get_object_or_404(Application, id=application_id, student=profile)

    requirements = application.scholarship.requirements.all()

    if request.method == 'POST':
        for requirement in requirements:
            file = request.FILES.get(f'requirement_{requirement.id}')

            if file:
                existing_document = UploadedDocument.objects.filter(
                    application=application,
                    requirement=requirement
                ).first()

                if existing_document:
                    existing_document.file = file
                    existing_document.save()
                else:
                    UploadedDocument.objects.create(
                        application=application,
                        requirement=requirement,
                        file=file
                    )

        messages.success(request, 'Documents uploaded successfully.')
        return redirect('my_applications')

    uploaded_documents = UploadedDocument.objects.filter(application=application)

    uploaded_map = {}
    for doc in uploaded_documents:
        uploaded_map[doc.requirement_id] = doc

    return render(request, 'core/upload_documents.html', {
        'application': application,
        'requirements': requirements,
        'uploaded_map': uploaded_map,
    })


@login_required
def application_documents(request, application_id):
    profile = get_object_or_404(StudentProfile, user=request.user)
    application = get_object_or_404(Application, id=application_id, student=profile)
    documents = UploadedDocument.objects.filter(application=application)

    return render(request, 'core/application_documents.html', {
        'application': application,
        'documents': documents,
    })

@login_required
def edit_profile(request):
    if request.method == 'POST':
        try:
            profile = request.user.studentprofile
        except StudentProfile.DoesNotExist:
            messages.error(request, 'Student profile not found.')
            return redirect('dashboard')
        
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        contact_number = request.POST.get('contact_number', '').strip()
        address = request.POST.get('address', '').strip()
        
        try:
            request.user.first_name = first_name
            request.user.last_name = last_name
            request.user.email = email
            request.user.save()
            
            profile.contact_number = contact_number
            profile.address = address
            profile.save()
            
            messages.success(request, 'Profile updated successfully!')
        except Exception as e:
            messages.error(request, f'Error: {str(e)}')
        
        return redirect('dashboard')
    
    return redirect('dashboard')


@login_required
@require_POST
def upload_profile_picture(request):
    """Handle profile picture upload via AJAX"""
    try:
        profile = request.user.studentprofile
    except StudentProfile.DoesNotExist:
        return JsonResponse({
            'success': False,
            'message': 'Student profile not found.'
        }, status=404)
    
    if 'profile_picture' not in request.FILES:
        return JsonResponse({
            'success': False,
            'message': 'No file provided.'
        }, status=400)
    
    file = request.FILES['profile_picture']
    
    allowed_types = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']
    if file.content_type not in allowed_types:
        return JsonResponse({
            'success': False,
            'message': 'Only image files are allowed (JPEG, PNG, GIF, WebP).'
        }, status=400)

    if file.size > 5 * 1024 * 1024:
        return JsonResponse({
            'success': False,
            'message': 'File size must be less than 5MB.'
        }, status=400)
    
    try:
        profile.profile_picture = file
        profile.save()
        return JsonResponse({
            'success': True,
            'message': 'Profile picture updated successfully!',
            'image_url': profile.profile_picture.url if profile.profile_picture else None
        })
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Error uploading profile picture: {str(e)}'
        }, status=500)

@admin_required
def admin_applications(request):
    applications = Application.objects.select_related(
        'student__user',
        'scholarship'
    ).order_by('-applied_at')

    status = request.GET.get('status', '').strip()
    scholarship_id = request.GET.get('scholarship', '').strip()
    completeness = request.GET.get('completeness', '').strip()
    search = request.GET.get('search', '').strip()

    if status:
        applications = applications.filter(status=status)

    if scholarship_id:
        applications = applications.filter(scholarship_id=scholarship_id)

    if search:
        applications = applications.filter(
            Q(student__user__username__icontains=search) |
            Q(student__student_number__icontains=search)
        )

    applications = applications.order_by('-applied_at')

    if completeness == 'complete':
        applications = [app for app in applications if app.is_complete()]
    elif completeness == 'incomplete':
        applications = [app for app in applications if not app.is_complete()]

    scholarships = Scholarship.objects.all().order_by('title')

    return render(request, 'core/admin_applications.html', {
        'applications': applications,
        'scholarships': scholarships,
        'selected_status': status,
        'selected_scholarship': scholarship_id,
        'selected_completeness': completeness,
        'search': search,
    })


@admin_required
@admin_required
def admin_application_detail(request, application_id):
    application = get_object_or_404(
        Application.objects.select_related('student__user', 'scholarship'),
        id=application_id
    )

    documents = UploadedDocument.objects.filter(application=application)
    history = application.status_history.select_related('changed_by').order_by('-changed_at')

    return render(request, 'core/admin_application_detail.html', {
        'application': application,
        'documents': documents,
        'history': history,
        'status_choices': Application.STATUS_CHOICES,
    })


@admin_required
@admin_required
def download_application_documents(request, application_id):
    application = get_object_or_404(Application, id=application_id)
    documents = UploadedDocument.objects.filter(application=application)
    
    if not documents.exists():
        messages.error(request, 'No documents to download')
        return redirect('admin_application_detail', application_id=application.id)
    
    zip_buffer = BytesIO()
    has_files = False
    
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for doc in documents:
            if doc.file:
                try:
                    file_path = os.path.join(settings.MEDIA_ROOT, str(doc.file))
                    
                    if os.path.exists(file_path):
                        file_name = os.path.basename(file_path)
                        requirement_name = doc.requirement.name.replace(' ', '_')
                        zip_path = f"{requirement_name}/{file_name}"
                        
                        with open(file_path, 'rb') as f:
                            zip_file.writestr(zip_path, f.read())
                        has_files = True
                    else:
                        print(f"File not found: {file_path}")
                except Exception as e:
                    print(f"Error: {e}")
    
    if not has_files:
        messages.error(request, 'No valid files found to download')
        return redirect('admin_application_detail', application_id=application.id)
    
    zip_buffer.seek(0)
    filename = f"{application.student.student_number}_documents.zip"
    
    return FileResponse(
        zip_buffer,
        as_attachment=True,
        filename=filename,
        content_type='application/zip'
    )


@admin_required
def update_application_status(request, application_id):
    application = get_object_or_404(Application, id=application_id)

    if request.method == 'POST':
        new_status = request.POST.get('status')
        valid_statuses = [choice[0] for choice in Application.STATUS_CHOICES]

        if new_status in valid_statuses:
            if new_status == 'Approved' and not application.is_complete():
                messages.error(request, 'This application cannot be approved because required documents are still missing.')
                return redirect('admin_application_detail', application_id=application.id)

            old_status = application.status

            if old_status != new_status:
                application.status = new_status
                application.save()

                ApplicationStatusHistory.objects.create(
                    application=application,
                    old_status=old_status,
                    new_status=new_status,
                    changed_by=request.user
                )

                Notification.objects.create(
                    student=application.student,
                    title='Application Status Updated',
                    message=(
                        f'Your application for "{application.scholarship.title}" '
                        f'was updated from {old_status} to {new_status}.'
                    )
                )

                messages.success(request, 'Application status updated successfully.')
            else:
                messages.warning(request, 'The selected status is the same as the current status.')

    return redirect('admin_application_detail', application_id=application.id)

@admin_required
def reports_dashboard(request):
    applications = Application.objects.select_related('student__user', 'scholarship')

    total_applications = applications.count()
    pending_count = applications.filter(status='Pending').count()
    approved_count = applications.filter(status='Approved').count()
    rejected_count = applications.filter(status='Rejected').count()
    claimed_count = applications.filter(status='Claimed').count()
    complete_count = sum(1 for application in applications if application.is_complete())
    incomplete_count = total_applications - complete_count
    scholarships = Scholarship.objects.all().order_by('title')

    return render(request, 'core/reports_dashboard.html', {
        'total_applications': total_applications,
        'pending_count': pending_count,
        'approved_count': approved_count,
        'rejected_count': rejected_count,
        'claimed_count': claimed_count,
        'complete_count': complete_count,
        'incomplete_count': incomplete_count,
        'scholarships': scholarships,
    })


@admin_required
def export_applications_csv(request):
    applications = Application.objects.select_related('student__user', 'scholarship').order_by('-applied_at')

    status = request.GET.get('status', '').strip()
    scholarship_id = request.GET.get('scholarship', '').strip()
    completeness = request.GET.get('completeness', '').strip()
    search = request.GET.get('search', '').strip()

    if status:
        applications = applications.filter(status=status)

    if scholarship_id:
        applications = applications.filter(scholarship_id=scholarship_id)

    if search:
        applications = applications.filter(
            Q(student__user__username__icontains=search) |
            Q(student__student_number__icontains=search)
        )

    if completeness == 'complete':
        applications = [app for app in applications if app.is_complete()]
    elif completeness == 'incomplete':
        applications = [app for app in applications if not app.is_complete()]

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="applications_report.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'Student Username',
        'Student Number',
        'Course',
        'Year Level',
        'GPA',
        'Scholarship',
        'Status',
        'Documents Complete',
        'Date Applied',
    ])

    for application in applications:
        writer.writerow([
            application.student.user.username,
            application.student.student_number,
            application.student.course,
            application.student.year_level,
            application.student.gpa,
            application.scholarship.title,
            application.status,
            'Yes' if application.is_complete() else 'No',
            application.applied_at.strftime('%Y-%m-%d %H:%M:%S'),
        ])

    return response

@login_required
def submit_message(request):
    profile = StudentProfile.objects.filter(user=request.user).first()

    if not profile:
        messages.error(request, 'No student profile is linked to this account.')
        return redirect('dashboard')

    if request.method == 'POST':
        form = StudentMessageForm(request.POST)
        if form.is_valid():
            student_message = form.save(commit=False)
            student_message.student = profile
            student_message.save()
            messages.success(request, 'Your message has been submitted successfully.')
            return redirect('my_messages')
    else:
        form = StudentMessageForm()

    return render(request, 'core/submit_message.html', {'form': form})


@login_required
def my_messages(request):
    profile = StudentProfile.objects.filter(user=request.user).first()

    if not profile:
        messages.error(request, 'No student profile is linked to this account.')
        return redirect('dashboard')

    student_messages = StudentMessage.objects.filter(student=profile).order_by('-created_at')

    return render(request, 'core/my_messages.html', {
        'student_messages': student_messages
    })

@admin_required
def admin_messages(request):
    """Admin view to manage all messages with search and filter"""
    student_messages = StudentMessage.objects.select_related('student__user').order_by('-created_at')

    search_query = request.GET.get('search', '')
    if search_query:
        student_messages = student_messages.filter(
            Q(student__user__username__icontains=search_query) |
            Q(student__student_number__icontains=search_query) |
            Q(subject__icontains=search_query)
        )

    message_type = request.GET.get('message_type', '')
    if message_type:
        student_messages = student_messages.filter(message_type=message_type)

    status = request.GET.get('status', '')
    if status:
        student_messages = student_messages.filter(status=status)

    all_messages = StudentMessage.objects.all()
    total_count = all_messages.count()
    pending_count = all_messages.filter(status='Pending').count()
    resolved_count = all_messages.filter(status='Resolved').count()

    context = {
        'student_messages': student_messages,
        'search': search_query,
        'selected_type': message_type,
        'selected_status': status,
        'total_count': total_count,
        'pending_count': pending_count,
        'resolved_count': resolved_count,
    }

    return render(request, 'core/admin_messages.html', context)

@admin_required
def admin_message_detail(request, message_id):
    student_message = get_object_or_404(
        StudentMessage.objects.select_related('student__user'),
        id=message_id
    )

    form = AdminMessageResponseForm(instance=student_message)

    return render(request, 'core/admin_message_detail.html', {
        'student_message': student_message,
        'form': form,
    })


@admin_required
def update_message_status(request, message_id):
    student_message = get_object_or_404(StudentMessage, id=message_id)

    if request.method == 'POST':
        form = AdminMessageResponseForm(request.POST, instance=student_message)

        if form.is_valid():
            updated_message = form.save(commit=False)

            response_text = form.cleaned_data.get('admin_response', '').strip()
            new_status = form.cleaned_data.get('status')

            if new_status == 'Resolved' and not response_text:
                messages.error(request, 'A response is required before marking this message as resolved.')
                return redirect('admin_message_detail', message_id=student_message.id)

            if response_text:
                updated_message.responded_by = request.user
                updated_message.responded_at = timezone.now()

            updated_message.save()

            Notification.objects.create(
                student=student_message.student,
                title='Message Response Updated',
                message=(
                    f'Your {student_message.message_type.lower()} titled '
                    f'"{student_message.subject}" has been updated. '
                    f'Current status: {updated_message.status}.'
                )
            )

            messages.success(request, 'Message response updated successfully.')

    return redirect('admin_message_detail', message_id=student_message.id)

@login_required
def recommended_scholarships(request):
    profile = StudentProfile.objects.filter(user=request.user).first()

    if not profile:
        messages.error(request, 'No student profile is linked to this account.')
        return redirect('dashboard')

    recommendations = profile.recommended_scholarships()

    return render(request, 'core/recommended_scholarships.html', {
        'recommendations': recommendations,
        'profile': profile,
    })

@login_required
def my_notifications(request):
    profile = StudentProfile.objects.filter(user=request.user).first()

    if not profile:
        messages.error(request, 'No student profile is linked to this account.')
        return redirect('dashboard')

    notifications = Notification.objects.filter(student=profile).order_by('-created_at')

    return render(request, 'core/my_notifications.html', {
        'notifications': notifications
    })


@login_required
def mark_notification_as_read(request, notification_id):
    profile = StudentProfile.objects.filter(user=request.user).first()

    if not profile:
        messages.error(request, 'No student profile is linked to this account.')
        return redirect('dashboard')

    notification = get_object_or_404(Notification, id=notification_id, student=profile)
    notification.is_read = True
    notification.save()

    return redirect('my_notifications')

@login_required
def announcements_list(request):
    announcements = Announcement.objects.filter(is_active=True).order_by('-created_at')
    
    search = request.GET.get('search', '').strip()
    if search:
        announcements = announcements.filter(
            Q(title__icontains=search) | Q(body__icontains=search)
        )
    
    filter_type = request.GET.get('type', '').strip()
    if filter_type == 'featured':
        announcements = announcements.filter(is_pinned=True)
    elif filter_type == 'recent':
        announcements = announcements.filter(is_pinned=False)
    
    context = {
        'announcements': announcements,
        'search': search,
        'filter_type': filter_type,
    }
    
    return render(request, 'core/announcements_list.html', context)


@admin_required
def admin_announcements(request):
    announcements = Announcement.objects.select_related('created_by').order_by('-created_at')
    announcements = Announcement.objects.all().order_by('-created_at')
    active_count = announcements.filter(is_active=True).count()
    inactive_count = announcements.filter(is_active=False).count()
    
    context = {
        'announcements': announcements,
        'active_count': active_count,
        'inactive_count': inactive_count,
    }
    return render(request, 'core/admin_announcements.html', context)
    return render(request, 'core/admin_announcements.html', {
        'announcements': announcements
    })


@admin_required
def create_announcement(request):
    if request.method == 'POST':
        form = AnnouncementForm(request.POST)
        if form.is_valid():
            announcement = form.save(commit=False)
            announcement.created_by = request.user
            announcement.save()
            messages.success(request, 'Announcement created successfully.')
            return redirect('admin_announcements')
    else:
        form = AnnouncementForm()

    return render(request, 'core/create_announcement.html', {
        'form': form
    })

@login_required
def announcements_list(request):
    """Display active announcements for students"""
    announcements = Announcement.objects.filter(is_active=True).order_by('-created_at')

    return render(request, 'core/announcements_list.html', {
        'announcements': announcements
    })


@admin_required
def admin_announcements(request):
    """Admin view to manage all announcements with search, filter, and pagination"""
    announcements = Announcement.objects.all().order_by('-created_at')
    
    search_query = request.GET.get('search', '')
    if search_query:
        announcements = announcements.filter(
            Q(title__icontains=search_query) | Q(body__icontains=search_query)
        )

    status = request.GET.get('status', 'all')
    if status == 'active':
        announcements = announcements.filter(is_active=True)
    elif status == 'inactive':
        announcements = announcements.filter(is_active=False)
    
    all_announcements = Announcement.objects.all()
    total_count = all_announcements.count()
    active_count = all_announcements.filter(is_active=True).count()
    inactive_count = all_announcements.filter(is_active=False).count()

    paginator = Paginator(announcements, 3)
    page_number = request.GET.get('page', 1)
    announcements_page = paginator.get_page(page_number)
    
    context = {
        'announcements': announcements_page,
        'search_query': search_query,
        'status': status,
        'total_count': total_count,
        'active_count': active_count,
        'inactive_count': inactive_count,
    }
    
    return render(request, 'core/admin_announcements.html', context)


@admin_required
def create_announcement(request):
    """Create a new announcement"""
    if request.method == 'POST':
        form = AnnouncementForm(request.POST)
        if form.is_valid():
            announcement = form.save(commit=False)
            announcement.created_by = request.user
            announcement.save()
            messages.success(request, 'Announcement created successfully.')
            return redirect('admin_announcements')
    else:
        form = AnnouncementForm()

    return render(request, 'core/create_announcement.html', {
        'form': form
    })


@admin_required
def edit_announcement(request, announcement_id):
    """Edit an existing announcement"""
    announcement = get_object_or_404(Announcement, id=announcement_id)

    if request.method == 'POST':
        form = AnnouncementForm(request.POST, instance=announcement)
        if form.is_valid():
            form.save()
            messages.success(request, 'Announcement updated successfully.')
            return redirect('admin_announcements')
    else:
        form = AnnouncementForm(instance=announcement)

    return render(request, 'core/edit_announcement.html', {
        'form': form,
        'announcement': announcement,
    })


@admin_required
def delete_announcement(request, announcement_id):
    """Delete an announcement (POST only)"""
    announcement = get_object_or_404(Announcement, id=announcement_id)
    
    if request.method == 'POST':
        title = announcement.title
        announcement.delete()
        messages.success(request, f'Announcement "{title}" has been deleted successfully!')
        return redirect('admin_announcements')
    
    return redirect('admin_announcements')

@admin_required
def send_admin_message(request, application_id):
    application = get_object_or_404(Application, id=application_id)
    
    if request.method == 'POST':
        subject = request.POST.get('subject', '').strip()
        body = request.POST.get('body', '').strip()
        message_type = request.POST.get('message_type', '').strip()
        
        if subject and body and message_type:
            student_message = StudentMessage.objects.create(
                student=application.student,
                subject=subject,
                body=body,
                message_type=message_type,
                status='Resolved'
            )
            
            Notification.objects.create(
                student=application.student,
                title='New Message from Admin',
                message=f'You have received a new message: {subject}'
            )
            
            messages.success(request, 'Message sent to student successfully.')
        else:
            messages.error(request, 'All fields are required.')
    
    return redirect('admin_application_detail', application_id=application.id)

@login_required
def check_new_notifications(request):
    profile = StudentProfile.objects.filter(user=request.user).first()
    
    if not profile:
        return JsonResponse({
            'new_notifications': [],
            'unread_count': 0
        })
    
    unread_notifications = Notification.objects.filter(
        student=profile,
        is_read=False
    ).order_by('-created_at')[:5]
    
    notifications_data = [
        {
            'id': notif.id,
            'title': notif.title,
            'message': notif.message,
            'created_at': notif.created_at.strftime('%Y-%m-%d %H:%M:%S'),
        }
        for notif in unread_notifications
    ]
    
    return JsonResponse({
        'new_notifications': notifications_data,
        'unread_count': len(unread_notifications)
    })

@login_required
def announcements_list(request):
    announcements = Announcement.objects.filter(is_active=True).order_by('-created_at')
    
    context = {
        'announcements': announcements,
    }
    
    return render(request, 'core/announcements_list.html', context)