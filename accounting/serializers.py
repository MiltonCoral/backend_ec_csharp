from rest_framework import serializers
from .models import Account, JournalEntry, JournalEntryLine

class AccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = '__all__'

class JournalEntryLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = JournalEntryLine
        fields = '__all__'
        
    def validate(self, data):
        if not data.get('debit') and not data.get('credit'):
            raise serializers.ValidationError("A journal entry line must have either a debit or a credit.")
        if data.get('debit') and data.get('credit'):
            raise serializers.ValidationError("A journal entry line cannot have both a debit and a credit.")
        return data

class JournalEntrySerializer(serializers.ModelSerializer):
    lines = JournalEntryLineSerializer(many=True, source='journalentryline_set')

    class Meta:
        model = JournalEntry
        fields = ['id', 'date', 'description', 'lines', 'is_posted']
        read_only_fields = ['is_posted']

    def validate(self, data):
        lines_data = data.get('journalentryline_set')
        total_debits = sum(line.get('debit', 0) for line in lines_data)
        total_credits = sum(line.get('credit', 0) for line in lines_data)
        if total_debits != total_credits:
            raise serializers.ValidationError("Total debits and credits must be equal for a valid journal entry.")
        return data

    def create(self, validated_data):
        lines_data = validated_data.pop('journalentryline_set')
        journal_entry = JournalEntry.objects.create(**validated_data)
        for line_data in lines_data:
            JournalEntryLine.objects.create(journal_entry=journal_entry, **line_data)
        return journal_entry