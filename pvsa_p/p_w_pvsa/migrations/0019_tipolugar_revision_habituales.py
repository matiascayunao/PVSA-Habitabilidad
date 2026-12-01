from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("p_w_pvsa", "0018_historico_identidad_variante")]

    operations = [
        migrations.AddField(
            model_name="tipolugar",
            name="revision_habituales",
            field=models.PositiveBigIntegerField(default=0, editable=False),
        ),
    ]
