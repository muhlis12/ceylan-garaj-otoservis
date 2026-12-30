from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from .models import BranchMembership

User = get_user_model()


class AdminUserCreateForm(UserCreationForm):
    """Admin panel icin kullanici olusturma formu."""

    branch_role = forms.ChoiceField(choices=BranchMembership.ROLE_CHOICES, label="Şube rolü", widget=forms.Select(attrs={"class": "form-control"}))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for k in ["username", "first_name", "last_name", "email"]:
            self.fields[k].widget.attrs.update({"class": "form-control"})
        self.fields["password1"].widget.attrs.update({"class": "form-control"})
        self.fields["password2"].widget.attrs.update({"class": "form-control"})

        self.fields["first_name"].required = False
        self.fields["last_name"].required = False
        self.fields["email"].required = False


class AdminUserUpdateForm(forms.ModelForm):
    """Admin panel icin kullanici guncelleme formu.

    Not: Sifre degistirmek istersen yeni sifre alanlarini doldur.
    """

    branch_role = forms.ChoiceField(choices=BranchMembership.ROLE_CHOICES, label="Şube rolü", widget=forms.Select(attrs={"class": "form-control"}))

    new_password1 = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
        label="Yeni Şifre",
    )
    new_password2 = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
        label="Yeni Şifre (Tekrar)",
    )

    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email", "is_active")
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control"}),
            "first_name": forms.TextInput(attrs={"class": "form-control"}),
            "last_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
        }
        labels = {
            "is_active": "Aktif",
        }

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("new_password1")
        p2 = cleaned.get("new_password2")
        if (p1 or p2) and p1 != p2:
            raise forms.ValidationError("Yeni şifreler eşleşmiyor.")
        if p1:
            validate_password(p1, self.instance)
        return cleaned
class BranchBrandForm(forms.ModelForm):
    class Meta:
        from .models import Branch
        model = Branch
        fields = ["receipt_name","receipt_services","instagram_url","receipt_logo"]
        labels = {"receipt_name":"Fiş başlığı","receipt_services":"Hizmet satırı","instagram_url":"Instagram bağlantısı","receipt_logo":"Logo"}
    def clean_receipt_logo(self):
        file=self.cleaned_data.get("receipt_logo")
        if self.files.get("receipt_logo") and file.size>2*1024*1024:
            raise forms.ValidationError("Logo en çok 2 MB olabilir.")
        return file
    def clean_instagram_url(self):
        from urllib.parse import urlsplit
        url=self.cleaned_data.get("instagram_url","")
        if url:
            p=urlsplit(url)
            if p.scheme!="https" or p.hostname not in ("www.instagram.com","instagram.com"):
                raise forms.ValidationError("HTTPS Instagram profil bağlantısı girin.")
        return url
