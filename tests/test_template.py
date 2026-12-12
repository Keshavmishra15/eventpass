import pathlib
import unittest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]

class CloudFormationLoader(yaml.SafeLoader):
    pass

def unknown_tag(loader, tag_suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)
CloudFormationLoader.add_multi_constructor("!", unknown_tag)

class TemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = yaml.load((ROOT / "template.yaml").read_text(), Loader=CloudFormationLoader)

    def test_single_application_dynamodb_table(self):
        tables = [r for r in self.template["Resources"].values() if r.get("Type") == "AWS::DynamoDB::Table"]
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["Properties"]["TableName"], "EventManagementDB")

    def test_four_secondary_indexes(self):
        table = next(r for r in self.template["Resources"].values() if r.get("Type") == "AWS::DynamoDB::Table")
        names = {x["IndexName"] for x in table["Properties"]["GlobalSecondaryIndexes"]}
        self.assertEqual(names, {"GSI1", "GSI2", "GSI3", "GSI4"})

    def test_cognito_roles_exist(self):
        resources = self.template["Resources"]
        self.assertIn("OrganiserGroup", resources)
        self.assertIn("VolunteerGroup", resources)
        self.assertIn("AttendeeGroup", resources)

if __name__ == "__main__":
    unittest.main()
