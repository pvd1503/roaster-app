from django.shortcuts import render, redirect
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework_simplejwt.tokens import RefreshToken

from .serializers import UserSerializer, RegisterSerializer, LoginSerializer
from .models import User
from .permissions import IsAdmin


# ─── API Views ───────────────────────────────────────────────

class RegisterAPIView(generics.CreateAPIView):
    """API: Register new user (Admin only)."""
    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [IsAdmin]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginAPIView(generics.GenericAPIView):
    """API: Login and get JWT tokens."""
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data['user']
        refresh = RefreshToken.for_user(user)
        return Response({
            'user': UserSerializer(user).data,
            'tokens': {
                'refresh': str(refresh),
                'access': str(refresh.access_token),
            }
        })


class UserListAPIView(generics.ListAPIView):
    """API: List all users (Admin only)."""
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAdmin]


class UserProfileAPIView(generics.RetrieveUpdateAPIView):
    """API: Get/update own profile."""
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


# ─── Template Views ──────────────────────────────────────────

def login_view(request):
    """Template: Login page."""
    if request.user.is_authenticated:
        return redirect('dashboard')
    
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            next_url = request.GET.get('next', '/')
            return redirect(next_url)
        else:
            messages.error(request, 'Tên đăng nhập hoặc mật khẩu không đúng.')
    
    return render(request, 'accounts/login.html')


def logout_view(request):
    """Template: Logout."""
    logout(request)
    return redirect('login')


@login_required
def user_management_view(request):
    """Template: User management (Admin only)."""
    if request.user.role != 'admin':
        messages.error(request, 'Bạn không có quyền truy cập.')
        return redirect('dashboard')
    
    users = User.objects.all().order_by('-created_at')
    return render(request, 'accounts/users.html', {'users': users})
