
# AI Coding Exercise: Corrected Code

def calculate_average(total_sales, days):

    # Validate the number of days
    if days <= 0:
        return "Error: Days must be greater than zero"

    average = total_sales / days

    return average


# Test 1: Valid input
print(calculate_average(100, 5))

# Test 2: Invalid input
print(calculate_average(100, 0))
