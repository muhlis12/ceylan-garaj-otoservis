from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError

def number(value, *, label="Tutar", positive=False, max_value=Decimal("99999999.99")):
    try:
        result = Decimal(str(value).strip().replace(",", "."))
        if not result.is_finite() or result < 0 or result > max_value or result != result.quantize(Decimal("0.01")) or (positive and result == 0):
            raise InvalidOperation
        return result.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f"{label}: geçerli {'pozitif' if positive else 'negatif olmayan'} bir değer girin (en çok iki ondalık).")
